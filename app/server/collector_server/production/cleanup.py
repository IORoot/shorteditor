from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

from collector_server.shared.database import Database
from collector_server.shared.worker import WorkerUnreachable
from collector_server.shared.worker_files import Files

from .output_paths import remove_inside

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class OwedCleanup:
    """A part-written folder that could not be removed because its disk could not be reached."""

    id: int
    disk: str  # the worker whose disk holds it, or this computer's id
    root: str
    path: str
    batch_id: int  # the batch the folder was made for; 0 for a row from before this was recorded


class CleanupLedger(Protocol):
    def owe(self, disk: str, root: str, path: str, batch_id: int) -> None: ...
    def owed(self, disk: str) -> list[OwedCleanup]: ...
    def disks(self) -> list[str]: ...
    def settled(self, owed_id: int) -> None: ...


class MemoryCleanups:
    """A ledger kept in memory only: for a runner that is not given the stored one."""

    def __init__(self) -> None:
        self._items: list[OwedCleanup] = []
        self._next = 1

    def owe(self, disk: str, root: str, path: str, batch_id: int) -> None:
        if not any((item.disk, item.root, item.path) == (disk, root, path) for item in self._items):
            self._items.append(OwedCleanup(self._next, disk, root, path, batch_id))
            self._next += 1

    def owed(self, disk: str) -> list[OwedCleanup]:
        return [item for item in self._items if item.disk == disk]

    def disks(self) -> list[str]:
        return sorted({item.disk for item in self._items})

    def settled(self, owed_id: int) -> None:
        self._items = [item for item in self._items if item.id != owed_id]


class StoredCleanups:
    """The ledger in the database, so a cleanup still owed survives a restart."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def owe(self, disk: str, root: str, path: str, batch_id: int) -> None:
        if not self._db.query("SELECT 1 FROM production_cleanups WHERE disk = ? AND root = ? AND path = ?", (disk, root, path)):
            self._db.execute("INSERT INTO production_cleanups (disk, root, path, batch_id) VALUES (?, ?, ?, ?)", (disk, root, path, batch_id))

    def owed(self, disk: str) -> list[OwedCleanup]:
        return [OwedCleanup(row["id"], row["disk"], row["root"], row["path"], row["batch_id"]) for row in self._db.query("SELECT id, disk, root, path, batch_id FROM production_cleanups WHERE disk = ? ORDER BY id", (disk,))]

    def disks(self) -> list[str]:
        return [row["disk"] for row in self._db.query("SELECT DISTINCT disk FROM production_cleanups ORDER BY disk")]

    def settled(self, owed_id: int) -> None:
        self._db.execute("DELETE FROM production_cleanups WHERE id = ?", (owed_id,))


def remove_or_owe(ledger: CleanupLedger, disk: str, root: str, path: str | None, files: Files, batch_id: int) -> None:
    """Removes a part-written folder inside the output folder. When the disk cannot be reached or read, the cleanup is
    recorded as owed, and settle_owed runs it when the disk is back."""
    if not path:
        return
    try:
        remove_inside(root, path, files)
    except (OSError, WorkerUnreachable):
        ledger.owe(disk, root, path, batch_id)


def settle_owed(ledger: CleanupLedger, disk: str, files: Files) -> int:
    """Runs the cleanups owed on one disk. Stops at the first one the disk cannot be reached for, and keeps the rest owed.
    Returns how many were done."""
    done = 0
    for item in ledger.owed(disk):
        try:
            remove_inside(item.root, item.path, files)
        except WorkerUnreachable:
            break
        except OSError as error:  # the disk answers but will not give the folder up: it is reported, not tried for ever
            _log.warning("could not remove %s on %s: %s", item.path, disk, error)
        ledger.settled(item.id)
        done += 1
    return done
