import re
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from collector_server.main import create_default_app

AUTOMATIC = re.compile(r"^short_editor-\d{4}-\d{2}-\d{2}_\d{12}-[A-Za-z0-9]+\.db$")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("SHORT_EDITOR_SEED_DEMO", "SHORT_EDITOR_CACHE", "SHORT_EDITOR_BACKUPS", "SHORT_EDITOR_IMAGE_SHA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SHORT_EDITOR_SEED_DEMO", "0")


def backup_names(tmp_path) -> list[str]:
    folder = tmp_path / "backups"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def automatic_names(tmp_path) -> list[str]:
    return [name for name in backup_names(tmp_path) if AUTOMATIC.match(name)]


def start(monkeypatch, tmp_path):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    monkeypatch.setenv("SHORT_EDITOR_BACKUPS", str(tmp_path / "backups"))
    return create_default_app()


def test_a_fresh_start_with_no_database_makes_no_backup(tmp_path, monkeypatch):
    start(monkeypatch, tmp_path)
    assert backup_names(tmp_path) == []


def test_each_later_start_adds_one_backup_named_with_the_date_and_the_image_sha(tmp_path, monkeypatch):
    start(monkeypatch, tmp_path)
    before = backup_names(tmp_path)
    start(monkeypatch, tmp_path)
    [added] = [name for name in backup_names(tmp_path) if name not in before]
    today = datetime.now(ZoneInfo("Europe/London")).strftime("%Y-%m-%d")
    assert added.startswith(f"short_editor-{today}_")
    assert added.endswith("-dev.db")  # development uses `dev` when no image sha is set


def test_the_image_sha_comes_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_IMAGE_SHA", "abc123")
    start(monkeypatch, tmp_path)
    start(monkeypatch, tmp_path)
    [name] = automatic_names(tmp_path)
    assert name.endswith("-abc123.db")


def test_after_more_than_ten_starts_only_the_newest_ten_automatic_backups_remain(tmp_path, monkeypatch):
    start(monkeypatch, tmp_path)
    created = []
    for _ in range(12):
        before = backup_names(tmp_path)
        start(monkeypatch, tmp_path)
        created += [name for name in backup_names(tmp_path) if name not in before]
    assert automatic_names(tmp_path) == sorted(created)[-10:]
    assert len(automatic_names(tmp_path)) == 10


def test_backups_that_are_not_automatic_are_neither_counted_nor_removed(tmp_path, monkeypatch):
    (tmp_path / "backups").mkdir()
    imported = tmp_path / "backups" / "short_editor-import-2026-12-01.db"
    imported.write_bytes(b"not counted")
    start(monkeypatch, tmp_path)
    for _ in range(11):
        start(monkeypatch, tmp_path)
    assert imported.exists()
    assert len(automatic_names(tmp_path)) == 10


def test_the_backup_is_a_consistent_copy_of_the_database(tmp_path, monkeypatch):
    db = tmp_path / "app.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE marker (value TEXT)")
        conn.execute("INSERT INTO marker VALUES ('written before the start')")
    conn.close()
    start(monkeypatch, tmp_path)
    [name] = automatic_names(tmp_path)
    with sqlite3.connect(tmp_path / "backups" / name) as copy:
        assert copy.execute("SELECT value FROM marker").fetchall() == [("written before the start",)]
    copy.close()
