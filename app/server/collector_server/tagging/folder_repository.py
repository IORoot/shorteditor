from __future__ import annotations

import sqlite3

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database


class TaggingFolder(CamelModel):
    id: int
    path: str


class FolderAlreadyListed(Exception):
    pass


class TaggingFolderRepository:
    """The folders the user has added to the Tagging tab, kept in the app's database."""

    def __init__(self, db: Database) -> None:
        self._db = db
        db.execute("CREATE TABLE IF NOT EXISTS tagging_folders (id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL UNIQUE)")

    def list(self) -> list[TaggingFolder]:
        return [TaggingFolder(id=row["id"], path=row["path"]) for row in self._db.query("SELECT id, path FROM tagging_folders ORDER BY id")]

    def add(self, path: str) -> TaggingFolder:
        try:
            cursor = self._db.execute("INSERT INTO tagging_folders (path) VALUES (?)", (path,))
        except sqlite3.IntegrityError as error:
            raise FolderAlreadyListed(path) from error
        return TaggingFolder(id=int(cursor.lastrowid), path=path)

    def remove(self, folder_id: int) -> bool:
        return self._db.execute("DELETE FROM tagging_folders WHERE id = ?", (folder_id,)).rowcount > 0
