from __future__ import annotations

from typing import Protocol

from ..shared.database import Database


class SshWorkers(Protocol):
    def worker_for_ssh(self, host: str, user: str) -> str | None: ...


def migrate_ssh_collectors(db: Database, workers: SshWorkers) -> int:
    """Turns each collector with a typed-in SSH source into a worker source, on a worker made from its host and user.

    Collectors that share a host and user share a worker. A collector whose host or user could not be a worker keeps no worker,
    and saving it asks for one. Safe to run again: it only touches collectors still typed as SSH. Returns how many it converted."""
    if "ssh_host" not in {row["name"] for row in db.query("PRAGMA table_info(collectors)")}:
        return 0  # an older database that never had the typed-in fields has nothing to convert
    rows = db.query("SELECT id, ssh_host, ssh_user FROM collectors WHERE source_type = 'ssh'")
    for row in rows:
        worker_id = workers.worker_for_ssh(row["ssh_host"].strip(), row["ssh_user"].strip())
        db.execute("UPDATE collectors SET source_type = 'worker', worker_id = ? WHERE id = ?", (worker_id or "", row["id"]))
    return len(rows)
