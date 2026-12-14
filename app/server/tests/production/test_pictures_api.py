import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from collector_server.main import create_default_app
from collector_server.shared.ffmpeg import _binary
from tests.production.helpers import requires_ffmpeg


def _clip(path, size="320x240", duration=3):
    subprocess.run([_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"testsrc=duration={duration}:size={size}:rate=10", str(path)], check=True)


@pytest.fixture
def batch_app(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    monkeypatch.setenv("SHORT_EDITOR_CACHE", str(tmp_path / "cache"))
    folder = tmp_path / "in"
    folder.mkdir()
    _clip(folder / "IMG_0182.mp4")
    client = TestClient(create_default_app())
    batch = client.post("/api/production/batches", json={"name": "Coach", "inputFolder": str(folder), "pipelineId": 1}).json()
    return client, batch["id"], folder


@requires_ffmpeg
@pytest.mark.full
def test_a_second_request_returns_the_picture_after_the_clip_is_removed(batch_app):
    client, batch_id, folder = batch_app
    first = client.get(f"/api/production/batches/{batch_id}/thumbnail")
    assert first.status_code == 200 and first.headers["content-type"] == "image/jpeg"
    (folder / "IMG_0182.mp4").unlink()
    second = client.get(f"/api/production/batches/{batch_id}/thumbnail")
    assert second.status_code == 200 and second.content == first.content


@requires_ffmpeg
@pytest.mark.full
def test_a_changed_clip_gives_a_new_picture(batch_app):
    client, batch_id, folder = batch_app
    first = client.get(f"/api/production/batches/{batch_id}/thumbnail")
    (folder / "IMG_0182.mp4").unlink()
    _clip(folder / "IMG_0182.mp4", size="160x120", duration=5)
    second = client.get(f"/api/production/batches/{batch_id}/thumbnail")
    assert second.status_code == 200 and second.content != first.content


def test_an_offline_clip_with_nothing_cached_gets_the_placeholder_not_an_error(batch_app):
    client, batch_id, folder = batch_app
    shutil.rmtree(folder)
    response = client.get(f"/api/production/batches/{batch_id}/thumbnail")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert response.headers["cache-control"] == "no-store"
    assert b"Clip not available" in response.content


def test_a_folder_with_no_clips_yet_is_still_a_404(batch_app):
    client, batch_id, folder = batch_app
    (folder / "IMG_0182.mp4").unlink()
    assert client.get(f"/api/production/batches/{batch_id}/thumbnail").status_code == 404


@requires_ffmpeg
@pytest.mark.full
def test_the_cache_folder_stays_under_its_limit_as_pictures_pile_up(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    monkeypatch.setenv("SHORT_EDITOR_CACHE", str(tmp_path / "cache"))
    client = TestClient(create_default_app())
    cache = tmp_path / "cache"
    batch_ids = []
    for index in range(6):  # one batch per folder, so each thumbnail is a different picture
        folder = tmp_path / f"in-{index}"
        folder.mkdir()
        _clip(folder / "IMG_0182.mp4", duration=3 + index)
        batch = client.post("/api/production/batches", json={"name": f"Coach {index}", "inputFolder": str(folder), "pipelineId": 1}).json()
        batch_ids.append(batch["id"])
    first = client.get(f"/api/production/batches/{batch_ids[0]}/thumbnail")
    assert first.status_code == 200
    one_picture = max(len(first.content), 1)
    app = client.app
    app.state.pictures.limit_bytes = int(one_picture * 2.5)  # room for about two pictures
    for batch_id in batch_ids:
        assert client.get(f"/api/production/batches/{batch_id}/thumbnail").status_code == 200
    total = sum(entry.stat().st_size for entry in cache.iterdir() if entry.name.endswith(".jpg"))
    assert 0 < total <= app.state.pictures.limit_bytes


def test_the_cache_limit_is_read_from_the_app_so_it_can_be_checked(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    app = create_default_app()
    assert app.state.pictures.limit_bytes > 0
