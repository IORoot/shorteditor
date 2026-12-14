from __future__ import annotations

import os
import sqlite3
import tempfile
from collections.abc import Callable
from contextlib import closing
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database
from collector_server.shared.start_up_backup import import_backup_name

from .app_settings import OPENROUTER_KEY, AppSettings
from .postiz_settings import POSTIZ_KEY
from .ssh_key import SSH_KEY_SETTING, WORKER_KEY_PREFIX

# The one list of secret settings. Export removes them; import keeps the ones the current database has.
SECRET_SETTINGS = (OPENROUTER_KEY, POSTIZ_KEY, SSH_KEY_SETTING)
SECRET_PREFIXES = (WORKER_KEY_PREFIX,)  # settings named with one of these are secret too: each worker's own SSH key
# A file without these tables is not a Short Editor database.
APP_TABLES = ("collectors", "runs", "moves", "app_settings", "pipelines", "production_batches", "production_cards")
_EXPORT_TYPE = "application/x-sqlite3"


class ImportResult(CamelModel):
    backup_name: str  # the copy of the database from before the import, in the backups folder


def _export_name(now: datetime) -> str:
    return f"short_editor-export-{now.strftime('%Y-%m-%d_%H%M%S')}.db"


def _remove_secrets(path: str) -> None:
    with closing(sqlite3.connect(path)) as conn:
        conn.executemany("DELETE FROM app_settings WHERE key = ?", [(key,) for key in SECRET_SETTINGS])
        conn.executemany("DELETE FROM app_settings WHERE substr(key, 1, ?) = ?", [(len(prefix), prefix) for prefix in SECRET_PREFIXES])
        conn.commit()
        conn.execute("VACUUM")  # rewrite the file so the deleted keys are not left in free pages


def _problem_with(path: str) -> str | None:
    """Why the file cannot be imported, or None when it is a Short Editor database."""
    try:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as conn:
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                return "That database is damaged"
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    except sqlite3.DatabaseError:
        return "That file is not a database"
    if not set(APP_TABLES) <= tables:
        return "That database is not from Short Editor"
    return None


def build_backup_router(
    db: Database,
    settings: AppSettings,
    *,
    backups_dir: str,
    now: Callable[[], datetime],
    has_running_card: Callable[[], bool],
    reload: Callable[[], None],
) -> APIRouter:
    router = APIRouter(prefix="/api/settings/backup", tags=["settings"])

    @router.get("/export")
    def export() -> Response:
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "export.db")
            db.copy_to(path)
            _remove_secrets(path)
            with open(path, "rb") as copy:
                data = copy.read()
        headers = {"Content-Disposition": f'attachment; filename="{_export_name(now())}"'}
        return Response(content=data, media_type=_EXPORT_TYPE, headers=headers)

    def restore(data: bytes) -> ImportResult:
        if has_running_card():
            raise HTTPException(status_code=409, detail="A card is running. Wait for it to finish, then import")
        with tempfile.TemporaryDirectory() as folder:
            staged = os.path.join(folder, "import.db")
            with open(staged, "wb") as file:
                file.write(data)
            problem = _problem_with(staged)
            if problem:
                raise HTTPException(status_code=400, detail=problem)
            names = [*SECRET_SETTINGS, *(name for prefix in SECRET_PREFIXES for name in settings.names_starting(prefix))]
            kept = {key: settings.get(key) for key in names}
            copy_name = import_backup_name(now())
            os.makedirs(backups_dir, exist_ok=True)
            db.copy_to(os.path.join(backups_dir, copy_name))
            db.restore_from(staged)
            reload()  # the imported file may be from an older install: bring it up to date and reset what was seen before
            for prefix in SECRET_PREFIXES:
                for name in settings.names_starting(prefix):
                    settings.put(name, None)  # one the file brought in does not stay
            for key, value in kept.items():
                settings.put(key, value)  # the secrets from before the import win; None removes one the file brought in
        return ImportResult(backup_name=copy_name)

    @router.post("/import", response_model=ImportResult)
    async def import_(request: Request) -> ImportResult:
        data = await request.body()
        return await run_in_threadpool(restore, data)

    return router
