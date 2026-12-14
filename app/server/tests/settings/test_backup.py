import re
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from collector_server.main import create_default_app

OCTET = {"Content-Type": "application/octet-stream"}
EXPORT = "/api/settings/backup/export"
IMPORT = "/api/settings/backup/import"
IMPORT_COPY = re.compile(r"^short_editor-import-\d{4}-\d{2}-\d{2}_\d{12}\.db$")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("SHORT_EDITOR_CACHE", "SHORT_EDITOR_BACKUPS", "SHORT_EDITOR_IMAGE_SHA", "SHORT_EDITOR_SEED_DEMO"):
        monkeypatch.delenv(name, raising=False)


def start(monkeypatch, folder, seed: bool = True) -> TestClient:
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("SHORT_EDITOR_DB", str(folder / "app.db"))
    monkeypatch.setenv("SHORT_EDITOR_BACKUPS", str(folder / "backups"))
    monkeypatch.setenv("SHORT_EDITOR_SEED_DEMO", "1" if seed else "0")
    return TestClient(create_default_app())


def collector_names(client: TestClient) -> list[str]:
    return [c["name"] for c in client.get("/api/collectors").json()]


def export_from(client: TestClient) -> bytes:
    response = client.get(EXPORT)
    assert response.status_code == 200
    return response.content


def a_database_from_another_install(monkeypatch, folder) -> bytes:
    """An export from an install with no demo collectors and no secret settings."""
    return export_from(start(monkeypatch, folder, seed=False))


def copies_from_imports(folder) -> list[str]:
    backups = folder / "backups"
    return sorted(p.name for p in backups.iterdir() if IMPORT_COPY.match(p.name)) if backups.exists() else []


def rows(path, sql: str) -> list[tuple]:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute(sql).fetchall()


def write(path, data: bytes):
    path.write_bytes(data)
    return path


def start_a_card(folder) -> None:
    with closing(sqlite3.connect(folder / "app.db")) as conn:
        conn.execute("INSERT INTO production_batches (name, input_folder, steps, output_root, created_at) VALUES ('Batch', '/in', '[]', '/out', '2026-12-14T10:00:00')")
        conn.execute("INSERT INTO production_cards (batch_id, number, status, created_at) VALUES (last_insert_rowid(), 1, 'running', '2026-12-14T10:00:00')")
        conn.commit()


def test_the_export_opens_as_a_database_and_holds_the_data(tmp_path, monkeypatch):
    client = start(monkeypatch, tmp_path)
    response = client.get(EXPORT)
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith("attachment")
    path = write(tmp_path / "export.db", response.content)
    assert "Coach Saturdays" in [name for (name,) in rows(path, "SELECT name FROM collectors")]


def test_the_export_has_no_secret_settings_and_no_trace_of_the_keys(tmp_path, monkeypatch):
    client = start(monkeypatch, tmp_path)
    client.put("/api/settings/ai", json={"key": "sk-or-secret-1234"})
    client.put("/api/settings/postiz", json={"url": "postiz.example", "key": "postiz-secret-9876"})
    data = export_from(client)
    assert b"sk-or-secret" not in data and b"postiz-secret" not in data
    path = write(tmp_path / "export.db", data)
    assert rows(path, "SELECT key FROM app_settings WHERE key IN ('openrouter_key', 'postiz_key')") == []
    assert client.get("/api/settings/ai").json()["keySet"] is True  # the live app keeps its key


def test_import_keeps_the_secret_settings_from_before(tmp_path, monkeypatch):
    other = a_database_from_another_install(monkeypatch, tmp_path / "other")
    client = start(monkeypatch, tmp_path / "here")
    client.put("/api/settings/ai", json={"key": "sk-or-kept-1234"})
    client.put("/api/settings/postiz", json={"key": "postiz-kept-5678"})
    assert client.post(IMPORT, content=other, headers=OCTET).status_code == 200
    assert client.get("/api/settings/ai").json()["keyHint"] == "...1234"
    assert client.get("/api/settings/postiz").json()["keyHint"] == "...5678"


def test_import_saves_a_copy_of_the_database_from_before_and_shows_the_new_data_straight_away(tmp_path, monkeypatch):
    other = a_database_from_another_install(monkeypatch, tmp_path / "other")
    client = start(monkeypatch, tmp_path / "here")
    assert "Coach Saturdays" in collector_names(client)
    response = client.post(IMPORT, content=other, headers=OCTET)
    assert response.status_code == 200
    assert collector_names(client) == []
    [copy] = copies_from_imports(tmp_path / "here")
    assert response.json()["backupName"] == copy
    assert "Coach Saturdays" in [name for (name,) in rows(tmp_path / "here" / "backups" / copy, "SELECT name FROM collectors")]


def test_an_import_copy_is_not_pruned_with_the_automatic_backups(tmp_path, monkeypatch):
    other = a_database_from_another_install(monkeypatch, tmp_path / "other")
    client = start(monkeypatch, tmp_path / "here")
    client.post(IMPORT, content=other, headers=OCTET)
    for _ in range(11):
        start(monkeypatch, tmp_path / "here")
    assert len(copies_from_imports(tmp_path / "here")) == 1


def test_a_file_that_is_not_a_database_is_refused_and_changes_nothing(tmp_path, monkeypatch):
    client = start(monkeypatch, tmp_path / "here")
    before = collector_names(client)
    response = client.post(IMPORT, content=b"this is not a database at all", headers=OCTET)
    assert response.status_code == 400
    assert collector_names(client) == before
    assert copies_from_imports(tmp_path / "here") == []


def test_a_database_without_the_app_tables_is_refused_and_changes_nothing(tmp_path, monkeypatch):
    stranger = tmp_path / "stranger.db"
    with closing(sqlite3.connect(stranger)) as conn:
        conn.execute("CREATE TABLE marker (value TEXT)")
        conn.commit()
    client = start(monkeypatch, tmp_path / "here")
    before = collector_names(client)
    response = client.post(IMPORT, content=stranger.read_bytes(), headers=OCTET)
    assert response.status_code == 400
    assert collector_names(client) == before
    assert copies_from_imports(tmp_path / "here") == []


def test_import_is_refused_while_a_card_is_running(tmp_path, monkeypatch):
    other = a_database_from_another_install(monkeypatch, tmp_path / "other")
    client = start(monkeypatch, tmp_path / "here")
    start_a_card(tmp_path / "here")
    before = collector_names(client)
    response = client.post(IMPORT, content=other, headers=OCTET)
    assert response.status_code == 409
    assert collector_names(client) == before
    assert copies_from_imports(tmp_path / "here") == []


def an_export_from_before_the_newer_columns(monkeypatch, folder) -> bytes:
    """An export from an older install, whose collectors table lacks columns added since."""
    path = write(folder / "older.db", export_from(start(monkeypatch, folder, seed=True)))
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("ALTER TABLE collectors DROP COLUMN ssh_host")
        conn.execute("ALTER TABLE collectors DROP COLUMN group_by")
        conn.commit()
    return path.read_bytes()


def test_an_import_from_an_older_install_works_without_a_restart(tmp_path, monkeypatch):
    older = an_export_from_before_the_newer_columns(monkeypatch, tmp_path / "older")
    client = start(monkeypatch, tmp_path / "here", seed=False)
    assert client.post(IMPORT, content=older, headers=OCTET).status_code == 200
    assert "Coach Saturdays" in collector_names(client)
