import os

import pytest
from fastapi.testclient import TestClient

from collector_server.main import create_default_app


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


def test_cache_and_backups_default_to_folders_next_to_the_database(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "data" / "app.db"))
    app = create_default_app()
    assert app.state.cache_dir == os.path.join(str(tmp_path / "data"), "cache")
    assert app.state.backups_dir == os.path.join(str(tmp_path / "data"), "backups")


def test_cache_and_backups_can_be_overridden(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    monkeypatch.setenv("SHORT_EDITOR_CACHE", str(tmp_path / "elsewhere" / "cache"))
    monkeypatch.setenv("SHORT_EDITOR_BACKUPS", str(tmp_path / "elsewhere" / "backups"))
    app = create_default_app()
    assert app.state.cache_dir == str(tmp_path / "elsewhere" / "cache")
    assert app.state.backups_dir == str(tmp_path / "elsewhere" / "backups")
