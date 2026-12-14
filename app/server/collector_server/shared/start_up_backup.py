from __future__ import annotations

import os
import re
import sqlite3
from datetime import datetime

from .cleanup import remove_oldest

KEEP_AUTOMATIC = 10
_AUTOMATIC = re.compile(r"^short_editor-\d{4}-\d{2}-\d{2}_\d{12}-[A-Za-z0-9]+\.db$")
_TIMESTAMP = "%Y-%m-%d_%H%M%S%f"  # fixed width, so names sort oldest to newest


def backup_name(now: datetime, image_sha: str) -> str:
    return f"short_editor-{now.strftime(_TIMESTAMP)}-{image_sha}.db"


def import_backup_name(now: datetime) -> str:
    """The copy kept before an import. Its name does not match the automatic pattern, so pruning ignores it."""
    return f"short_editor-import-{now.strftime(_TIMESTAMP)}.db"


def is_automatic(name: str) -> bool:
    return _AUTOMATIC.match(name) is not None


def back_up_database(db_path: str, backups_dir: str, *, now: datetime, image_sha: str) -> None:
    """Copy an existing database into the backups folder with SQLite's online backup, then keep the newest automatic copies."""
    if not os.path.exists(db_path):
        return
    os.makedirs(backups_dir, exist_ok=True)
    source = sqlite3.connect(db_path)
    try:
        target = sqlite3.connect(os.path.join(backups_dir, backup_name(now, image_sha)))
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()
    _keep_newest_automatic(backups_dir)


def _keep_newest_automatic(backups_dir: str) -> None:
    automatic = [os.path.join(backups_dir, name) for name in os.listdir(backups_dir) if is_automatic(name)]
    remove_oldest(automatic, oldest_first=os.path.basename, keep_count=KEEP_AUTOMATIC)
