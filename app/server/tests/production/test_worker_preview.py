import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.production.api import build_router
from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.picture_cache import PictureCache
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.models import StageRun
from collector_server.production.service import ProductionService
from collector_server.production.worker_preview import frame_on_worker
from collector_server.production.worker_store import FixedWorkers
from tests.production.helpers import FakePipelines
from tests.production.test_ssh_worker import fake_ssh, make_worker  # noqa: F401  (fake_ssh is a fixture)

NOW = "2026-11-17T10:00:00+00:00"
# Bytes with carriage returns and newlines in them: a picture must survive the terminal the worker's output passes through.
PICTURE = b"\xff\xd8\xff\r\n\x00\n\r\r\nfake-jpeg"

# Stand-ins for the worker's own programs. The fake ffmpeg writes PICTURE to its last argument, but fails at the
# seek times named in FAKE_FFMPEG_FAIL_AT, and logs how it was called. The fake ffprobe reports a 3.5 s clip.
FAKE_FFMPEG = f"""#!{sys.executable}
import os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_FFMPEG_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")
if args[args.index("-ss") + 1] in os.environ.get("FAKE_FFMPEG_FAIL_AT", "").split(","):
    sys.exit(1)
with open(args[-1], "wb") as out:
    out.write({PICTURE!r})
"""
FAKE_FFPROBE = f"""#!{sys.executable}
print("3.5")
"""


@pytest.fixture
def programs(tmp_path, monkeypatch):
    folder = tmp_path / "programs"
    folder.mkdir()
    for name, text in (("ffmpeg", FAKE_FFMPEG), ("ffprobe", FAKE_FFPROBE)):
        (folder / name).write_text(text)
        (folder / name).chmod(0o755)
    monkeypatch.setenv("FAKE_FFMPEG_LOG", str(tmp_path / "ffmpeg.log"))
    return folder


def mac(programs, **options):
    return make_worker(ffmpeg_path=str(programs / "ffmpeg"), ffprobe_path=str(programs / "ffprobe"), **options)


def ffmpeg_calls(tmp_path):
    log = tmp_path / "ffmpeg.log"
    return log.read_text().splitlines() if log.exists() else []


@pytest.fixture
def app(db, tmp_path, fake_ssh, programs):  # noqa: F811
    ensure_schema(db)
    workers = FixedWorkers({"mac": mac(programs)})
    service = ProductionService(BatchRepository(db), PassRepository(db), LogRepository(db), StageLibrary(build_registry()), FakePipelines(), lambda: NOW, str(tmp_path / "out"),
                                pictures=PictureCache(str(tmp_path / "cache")), workers=workers)
    api = FastAPI()
    api.include_router(build_router(service))
    return TestClient(api), service


def worker_batch(service, tmp_path):
    folder = tmp_path / "mac-clips"
    folder.mkdir(exist_ok=True)
    (folder / "IMG_0182.mp4").write_bytes(b"source media that must stay where it is")
    return folder, service._batches.create("Coach", str(folder), None, [], "mac", str(tmp_path / "out"), NOW)


def test_a_batch_thumbnail_is_a_picture_taken_by_the_worker_and_no_media_is_copied(app, tmp_path):
    client, service = app
    folder, batch = worker_batch(service, tmp_path)
    response = client.get(f"/api/production/batches/{batch.id}/thumbnail")
    assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
    assert response.content == PICTURE
    assert os.listdir(tmp_path / "cache") != [] and all(name.endswith(".jpg") for name in os.listdir(tmp_path / "cache"))  # only the picture is kept here
    assert not any(tmp_path.glob("out/**/*.mp4"))
    assert not os.path.exists(ffmpeg_calls(tmp_path)[0].split()[-1])  # the worker's temporary picture is removed once read


def test_a_clip_shorter_than_a_second_falls_back_to_its_first_frame(app, tmp_path, monkeypatch):
    client, service = app
    _, batch = worker_batch(service, tmp_path)
    monkeypatch.setenv("FAKE_FFMPEG_FAIL_AT", "1")
    assert client.get(f"/api/production/batches/{batch.id}/thumbnail").content == PICTURE
    assert [call.split("-ss ")[1].split()[0] for call in ffmpeg_calls(tmp_path)] == ["1", "0"]


def test_a_second_request_for_an_unchanged_clip_does_not_ask_the_worker_for_a_new_frame(app, tmp_path):
    client, service = app
    _, batch = worker_batch(service, tmp_path)
    client.get(f"/api/production/batches/{batch.id}/thumbnail")
    client.get(f"/api/production/batches/{batch.id}/thumbnail")
    assert len(ffmpeg_calls(tmp_path)) == 1


def worker_card(service, tmp_path):
    """A card of a worker batch whose scan found IMG_0182.mp4."""
    folder, batch = worker_batch(service, tmp_path)
    card = service._passes.create(batch.id, NOW, folder=str(folder))
    scan = StageRun(key="scan_folder", title="Scan folder", status="done", started_at=NOW, finished_at=NOW,
                    details={"kind": "clips", "total": 4.0, "clips": [{"name": "IMG_0182.mp4", "start": 0, "end": 4.0, "length": 4.0}]})
    service._passes.update(card.id, stages=[scan.model_dump()])
    return card.id


def test_a_card_thumbnail_is_taken_on_the_worker_too(app, tmp_path):
    client, service = app
    card_id = worker_card(service, tmp_path)
    response = client.get(f"/api/production/passes/{card_id}/thumbnail")
    assert response.status_code == 200 and response.content == PICTURE


def test_a_frame_grab_at_a_time_in_the_clip_is_taken_on_the_worker(app, tmp_path):
    client, service = app
    card_id = worker_card(service, tmp_path)
    response = client.get(f"/api/production/passes/{card_id}/still", params={"clip": "IMG_0182.mp4", "at": 2.5})
    assert response.status_code == 200 and response.content == PICTURE
    assert "-ss 2.500" in ffmpeg_calls(tmp_path)[0]


def test_a_frame_grab_from_an_unreachable_worker_shows_worker_unreachable(app, tmp_path, fake_ssh):
    client, service = app
    card_id = worker_card(service, tmp_path)
    fake_ssh.down("up.example")
    response = client.get(f"/api/production/passes/{card_id}/still", params={"clip": "IMG_0182.mp4", "at": 2.5})
    assert response.status_code == 200 and b"Worker unreachable" in response.content


def test_an_unreachable_worker_with_nothing_kept_shows_worker_unreachable(app, tmp_path, fake_ssh):
    client, service = app
    _, batch = worker_batch(service, tmp_path)
    fake_ssh.down("up.example")
    response = client.get(f"/api/production/batches/{batch.id}/thumbnail")
    assert response.status_code == 200 and response.headers["content-type"].startswith("image/svg+xml")
    assert b"Worker unreachable" in response.content and response.headers["cache-control"] == "no-store"


def test_an_unreachable_worker_still_shows_the_picture_kept_from_before(app, tmp_path, fake_ssh):
    client, service = app
    _, batch = worker_batch(service, tmp_path)
    first = client.get(f"/api/production/batches/{batch.id}/thumbnail")
    fake_ssh.down("up.example")
    second = client.get(f"/api/production/batches/{batch.id}/thumbnail")
    assert second.status_code == 200 and second.content == first.content == PICTURE


def test_a_folder_with_no_clip_on_the_worker_is_a_404(app, tmp_path):
    client, service = app
    folder = tmp_path / "empty"
    folder.mkdir()
    batch = service._batches.create("Coach", str(folder), None, [], "mac", str(tmp_path / "out"), NOW)
    assert client.get(f"/api/production/batches/{batch.id}/thumbnail").status_code == 404


def test_a_frame_that_ffmpeg_cannot_take_gives_nothing(programs, fake_ssh, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_FFMPEG_FAIL_AT", "2.000")
    assert frame_on_worker(mac(programs), "file:/x.mp4", "2.000", width=320) is None
    assert frame_on_worker(mac(programs), "file:/x.mp4", "1.000", width=320) == PICTURE
