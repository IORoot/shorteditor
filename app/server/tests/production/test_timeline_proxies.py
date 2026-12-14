import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.production.api import build_router
from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.models import StageRun
from collector_server.production.picture_cache import PictureCache
from collector_server.production.proxy_cache import ProxyCache
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService
from collector_server.production.worker_store import FixedWorkers
from tests.production.helpers import FakePipelines
from tests.production.test_ssh_worker import fake_ssh, make_worker  # noqa: F401  (fake_ssh is a fixture)

NOW = "2026-11-17T10:00:00+00:00"
PROXY_BYTES = b"\x00\x00\x00 ftypmp42\r\n\r\nlow-res"

# The worker's own programs. The fake ffmpeg writes PROXY_BYTES to its last argument and logs how it was called.
FAKE_FFMPEG = f"""#!{sys.executable}
import os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_FFMPEG_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
with open(args[-1], "wb") as out:
    out.write({PROXY_BYTES!r})
"""
FAKE_FFPROBE = f"#!{sys.executable}\nprint('6.0')\n"


@pytest.fixture
def app(db, tmp_path, fake_ssh, monkeypatch):  # noqa: F811
    programs = tmp_path / "programs"
    programs.mkdir()
    for name, text in (("ffmpeg", FAKE_FFMPEG), ("ffprobe", FAKE_FFPROBE)):
        (programs / name).write_text(text)
        (programs / name).chmod(0o755)
    monkeypatch.setenv("FAKE_FFMPEG_LOG", str(tmp_path / "ffmpeg.log"))
    ensure_schema(db)
    workers = FixedWorkers({"mac": make_worker(ffmpeg_path=str(programs / "ffmpeg"), ffprobe_path=str(programs / "ffprobe"))})
    service = ProductionService(BatchRepository(db), PassRepository(db), LogRepository(db), StageLibrary(build_registry()), FakePipelines(), lambda: NOW, str(tmp_path / "out"),
                                pictures=PictureCache(str(tmp_path / "cache")), workers=workers, proxies=ProxyCache(str(tmp_path / "proxies")))
    api = FastAPI()
    api.include_router(build_router(service))
    folder = tmp_path / "mac-clips"
    folder.mkdir()
    (folder / "IMG_0182.mp4").write_bytes(b"source media that must stay where it is")
    batch = service._batches.create("Coach", str(folder), None, [], "mac", str(tmp_path / "out"), NOW)
    card = service._passes.create(batch.id, NOW, folder=str(folder))
    scan = StageRun(key="scan_folder", title="Scan folder", status="done", started_at=NOW, finished_at=NOW,
                    details={"kind": "clips", "total": 6.0, "clips": [{"name": "IMG_0182.mp4", "start": 0, "end": 6.0, "length": 6.0}]})
    service._passes.update(card.id, stages=[scan.model_dump()])
    return TestClient(api), service, card.id, batch.id, tmp_path


def ffmpeg_calls(tmp_path):
    log = tmp_path / "ffmpeg.log"
    return log.read_text().splitlines() if log.exists() else []


def test_opening_the_timeline_makes_a_proxy_and_a_strip_on_the_worker_and_keeps_them_here(app):
    client, service, card_id, batch_id, tmp_path = app
    response = client.post(f"/api/production/passes/{card_id}/timeline")
    assert response.status_code == 200 and response.json() == {"clips": ["IMG_0182.mp4"]}
    assert len(ffmpeg_calls(tmp_path)) == 2
    assert sorted(name.rsplit(".", 1)[1] for name in os.listdir(tmp_path / "proxies" / str(batch_id))) == ["jpg", "mp4"]
    assert not any(tmp_path.glob("out/**/*.mp4"))  # no source media was copied


def test_the_proxy_is_what_plays_in_the_editor_and_opening_again_makes_nothing_new(app):
    client, _, card_id, _, tmp_path = app
    client.post(f"/api/production/passes/{card_id}/timeline")
    played = client.get(f"/api/production/passes/{card_id}/clip", params={"clip": "IMG_0182.mp4"})
    assert played.status_code == 200 and played.content == PROXY_BYTES
    client.post(f"/api/production/passes/{card_id}/timeline")
    assert len(ffmpeg_calls(tmp_path)) == 2


def test_the_frame_strip_is_served_as_a_picture(app):
    client, _, card_id, _, _ = app
    response = client.get(f"/api/production/passes/{card_id}/strip", params={"clip": "IMG_0182.mp4"})
    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"


def test_deleting_a_batch_removes_its_proxies(app):
    client, service, card_id, batch_id, tmp_path = app
    client.post(f"/api/production/passes/{card_id}/timeline")
    service._passes.update(card_id, status="approved")
    assert client.post("/api/production/batches/delete", json={"batchIds": [batch_id]}).status_code == 200
    assert not (tmp_path / "proxies" / str(batch_id)).exists()


def test_trims_still_save_while_the_worker_is_unreachable(app, fake_ssh):
    client, service, card_id, _, _ = app
    fake_ssh.down("up.example")
    response = client.put(f"/api/production/passes/{card_id}/trims", json={"clip": "IMG_0182.mp4", "trims": [{"start": 1.0, "end": 3.0}]})
    assert response.status_code == 200
    assert service._passes.get(card_id).overrides["apply_trims"]["trims"]["IMG_0182.mp4"] == [{"start": 1.0, "end": 3.0}]


def test_an_unreachable_worker_with_no_proxy_kept_says_worker_unreachable(app, fake_ssh):
    client, _, card_id, _, _ = app
    fake_ssh.down("up.example")
    response = client.get(f"/api/production/passes/{card_id}/clip", params={"clip": "IMG_0182.mp4"})
    assert response.status_code == 503 and response.json()["detail"] == "Worker unreachable"


def test_an_unreachable_worker_still_plays_the_proxy_kept_from_before(app, fake_ssh):
    client, _, card_id, _, _ = app
    client.post(f"/api/production/passes/{card_id}/timeline")
    fake_ssh.down("up.example")
    assert client.get(f"/api/production/passes/{card_id}/clip", params={"clip": "IMG_0182.mp4"}).content == PROXY_BYTES
