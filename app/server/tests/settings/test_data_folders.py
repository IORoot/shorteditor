import subprocess

import pytest
from fastapi.testclient import TestClient

from collector_server.main import create_default_app
from collector_server.shared.ffmpeg import _binary
from tests.production.helpers import requires_ffmpeg


def _clip(path, size="320x240", duration=3):
    subprocess.run([_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", f"testsrc=duration={duration}:size={size}:rate=10", str(path)], check=True)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("SHORT_EDITOR_SEED_DEMO", "SHORT_EDITOR_CACHE", "SHORT_EDITOR_BACKUPS"):
        monkeypatch.delenv(name, raising=False)


def test_with_the_seed_switch_off_a_fresh_database_has_no_demo_collectors_but_keeps_the_first_pipeline(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    monkeypatch.setenv("SHORT_EDITOR_SEED_DEMO", "0")
    client = TestClient(create_default_app())
    assert client.get("/api/collectors").json() == []
    [pipeline] = client.get("/api/pipeline/pipelines").json()
    assert pipeline["name"] == "Join clips"


def test_with_the_seed_switch_unset_the_demo_collectors_are_created(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    client = TestClient(create_default_app())
    names = [c["name"] for c in client.get("/api/collectors").json()]
    assert names[:2] == ["Coach Saturdays", "Camera A – Daily"]


def files_in(folder) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_backups_default_to_a_folder_next_to_the_database(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "data" / "app.db"))
    create_default_app()  # a first start makes the database
    create_default_app()  # a second start backs it up
    [backup] = files_in(tmp_path / "data" / "backups")
    assert backup.startswith("short_editor-") and backup.endswith(".db")


@requires_ffmpeg
@pytest.mark.full
def test_pictures_default_to_a_cache_folder_next_to_the_database(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    folder = tmp_path / "in"
    folder.mkdir()
    _clip(folder / "IMG_0182.mp4")
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "data" / "app.db"))
    client = TestClient(create_default_app())
    batch = client.post("/api/production/batches", json={"name": "Coach", "inputFolder": str(folder), "pipelineId": 1}).json()
    assert client.get(f"/api/production/batches/{batch['id']}/thumbnail").status_code == 200
    assert any(name.endswith(".jpg") for name in files_in(tmp_path / "data" / "cache"))


def test_backups_can_be_moved_elsewhere(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "data" / "app.db"))
    monkeypatch.setenv("SHORT_EDITOR_BACKUPS", str(tmp_path / "elsewhere" / "backups"))
    create_default_app()
    create_default_app()
    assert files_in(tmp_path / "data") == ["app.db"]
    assert len(files_in(tmp_path / "elsewhere" / "backups")) == 1


@requires_ffmpeg
@pytest.mark.full
def test_pictures_can_be_moved_elsewhere(tmp_path, monkeypatch):
    folder = tmp_path / "in"
    folder.mkdir()
    _clip(folder / "IMG_0182.mp4")
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    monkeypatch.setenv("SHORT_EDITOR_CACHE", str(tmp_path / "elsewhere" / "cache"))
    client = TestClient(create_default_app())
    batch = client.post("/api/production/batches", json={"name": "Coach", "inputFolder": str(folder), "pipelineId": 1}).json()
    assert client.get(f"/api/production/batches/{batch['id']}/thumbnail").status_code == 200
    assert files_in(tmp_path / "elsewhere" / "cache") != []
    assert not (tmp_path / "cache").exists()
