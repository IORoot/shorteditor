from __future__ import annotations

import sqlite3
from typing import Literal

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database

from .media_files import MediaKind

FileStatus = Literal["pending"]  # later work adds tagged and missing
PENDING: FileStatus = "pending"


class FileAlreadyRegistered(Exception):
    pass


class TaggedFile(CamelModel):
    id: int
    fingerprint: str
    path: str
    folder_id: int
    size: int
    kind: MediaKind
    first_seen_at: str
    status: FileStatus


class FileRepository:
    """The files registered from Tagging folders, each identified by its fingerprint."""

    def __init__(self, db: Database) -> None:
        self._db = db
        db.execute(
            "CREATE TABLE IF NOT EXISTS tagging_files ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL UNIQUE, path TEXT NOT NULL, folder_id INTEGER NOT NULL, "
            "size INTEGER NOT NULL, kind TEXT NOT NULL, first_seen_at TEXT NOT NULL, status TEXT NOT NULL)"
        )

    def find(self, fingerprint: str) -> TaggedFile | None:
        rows = self._db.query("SELECT * FROM tagging_files WHERE fingerprint = ?", (fingerprint,))
        return _file(rows[0]) if rows else None

    def add(self, *, fingerprint: str, path: str, folder_id: int, size: int, kind: MediaKind, first_seen_at: str) -> TaggedFile:
        try:
            cursor = self._db.execute(
                "INSERT INTO tagging_files (fingerprint, path, folder_id, size, kind, first_seen_at, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (fingerprint, path, folder_id, size, kind, first_seen_at, PENDING),
            )
        except sqlite3.IntegrityError as error:
            raise FileAlreadyRegistered(fingerprint) from error
        return TaggedFile(id=int(cursor.lastrowid), fingerprint=fingerprint, path=path, folder_id=folder_id, size=size, kind=kind, first_seen_at=first_seen_at, status=PENDING)

    def move(self, file_id: int, *, path: str, folder_id: int) -> None:
        self._db.execute("UPDATE tagging_files SET path = ?, folder_id = ? WHERE id = ?", (path, folder_id, file_id))

    def pending_counts(self) -> dict[int, int]:
        rows = self._db.query("SELECT folder_id, COUNT(*) AS n FROM tagging_files WHERE status = ? GROUP BY folder_id", (PENDING,))
        return {row["folder_id"]: row["n"] for row in rows}


def _file(row) -> TaggedFile:
    return TaggedFile(
        id=row["id"], fingerprint=row["fingerprint"], path=row["path"], folder_id=row["folder_id"], size=row["size"],
        kind=row["kind"], first_seen_at=row["first_seen_at"], status=row["status"],
    )
