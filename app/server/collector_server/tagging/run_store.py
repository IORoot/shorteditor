from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from collector_server.shared.database import Database

from .file_repository import stale_condition
from .stamps import CurrentStamps

RunStatus = Literal["running", "paused", "stopped", "finished"]
RUN_RUNNING: RunStatus = "running"
RUN_PAUSED: RunStatus = "paused"
RUN_STOPPED: RunStatus = "stopped"
RUN_FINISHED: RunStatus = "finished"
ACTIVE_RUN_STATUSES: tuple[RunStatus, ...] = (RUN_RUNNING, RUN_PAUSED)  # at most one run has one of these

ItemState = Literal["queued", "running", "done", "failed", "skipped"]
ITEM_QUEUED: ItemState = "queued"
ITEM_RUNNING: ItemState = "running"
ITEM_DONE: ItemState = "done"
ITEM_FAILED: ItemState = "failed"
ITEM_SKIPPED: ItemState = "skipped"
ITEM_STATES: tuple[ItemState, ...] = (ITEM_QUEUED, ITEM_RUNNING, ITEM_DONE, ITEM_FAILED, ITEM_SKIPPED)

PENDING = "pending"  # a file's status before it is tagged (file_repository.PENDING, written out here so SQL and Python agree on one place)

# What a run covers: the pending files (the default), the tagged files that are out of date, or both.
RunMode = Literal["pending", "retag", "all"]
MODE_PENDING: RunMode = "pending"
MODE_RETAG: RunMode = "retag"
MODE_ALL: RunMode = "all"
RUN_MODES: tuple[RunMode, ...] = (MODE_PENDING, MODE_RETAG, MODE_ALL)


def _files_to_tag(mode: RunMode, current: CurrentStamps) -> tuple[str, list[object]]:
    """The one rule for which files a run (and its preview) covers, as SQL from tagging_files `f` with its stamp `s`, and its parameters: the files of the mode
    that are not missing, in a folder that is on the Tagging folder list now. A pending file is one not yet tagged; an out of date one is decided by file_repository.stale_condition."""
    stale_sql, stale_params = stale_condition(current)
    pending = f"(f.status = '{PENDING}' AND f.missing = 0)"
    chosen, params = {
        MODE_PENDING: (pending, []),
        MODE_RETAG: (stale_sql, stale_params),
        MODE_ALL: (f"({pending} OR {stale_sql})", stale_params),
    }[mode]
    return f"FROM tagging_files f JOIN tagging_folders d ON d.id = f.folder_id LEFT JOIN tagging_stamps s ON s.file_id = f.id WHERE {chosen}", params


class RunAlreadyGoing(Exception):
    pass


class NothingToTag(Exception):
    pass


@dataclass(frozen=True)
class RunRow:
    id: int
    status: RunStatus
    message: str | None
    created_at: str
    finished_at: str | None


@dataclass(frozen=True)
class Claimed:
    run_id: int
    file_id: int


@dataclass(frozen=True)
class FailureRow:
    file_id: int
    path: str | None
    message: str


@dataclass(frozen=True)
class FilesToTag:
    images: int
    videos: int
    folders: int


def _run(row) -> RunRow:
    return RunRow(id=row["id"], status=row["status"], message=row["message"], created_at=row["created_at"], finished_at=row["finished_at"])


class RunStore:
    """Tagging runs and the files each one has to tag, kept in the app's database so a run survives a restart.

    A run's items are a snapshot taken when it starts. Every change that must be atomic (taking a file, stopping) is one transaction,
    and the database serialises all use of its one connection, so two workers can never take the same file."""

    def __init__(self, db: Database) -> None:
        self._db = db
        db.execute(
            "CREATE TABLE IF NOT EXISTS tagging_runs ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, status TEXT NOT NULL, message TEXT, created_at TEXT NOT NULL, finished_at TEXT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS tagging_run_items ("
            "run_id INTEGER NOT NULL REFERENCES tagging_runs(id), file_id INTEGER NOT NULL, state TEXT NOT NULL, message TEXT, updated_at TEXT, "
            "PRIMARY KEY (run_id, file_id))"
        )
        db.execute("CREATE INDEX IF NOT EXISTS tagging_run_items_by_state ON tagging_run_items (run_id, state, file_id)")
        db.execute("CREATE INDEX IF NOT EXISTS tagging_run_items_by_file ON tagging_run_items (file_id, state)")

    def files_to_tag(self, mode: RunMode, current: CurrentStamps) -> FilesToTag:
        source, params = _files_to_tag(mode, current)
        kinds = {row["kind"]: row["n"] for row in self._db.query(f"SELECT f.kind AS kind, COUNT(*) AS n {source} GROUP BY f.kind", params)}
        folders = self._db.query(f"SELECT COUNT(DISTINCT f.folder_id) AS n {source}", params)[0]["n"]
        return FilesToTag(images=kinds.get("image", 0), videos=kinds.get("video", 0), folders=folders)

    def create(self, now: str, mode: RunMode, current: CurrentStamps) -> RunRow:
        """Start a run over the files of the mode, oldest first. Raises RunAlreadyGoing, or NothingToTag when there is no such file, changing nothing."""
        source, params = _files_to_tag(mode, current)
        with self._db.transaction() as conn:
            if conn.execute(f"SELECT 1 FROM tagging_runs WHERE status IN ({_marks(ACTIVE_RUN_STATUSES)})", ACTIVE_RUN_STATUSES).fetchone():
                raise RunAlreadyGoing()
            run_id = int(conn.execute("INSERT INTO tagging_runs (status, created_at) VALUES (?, ?)", (RUN_RUNNING, now)).lastrowid)
            added = conn.execute(
                f"INSERT INTO tagging_run_items (run_id, file_id, state) SELECT ?, f.id, ? {source} ORDER BY f.id", (run_id, ITEM_QUEUED, *params)
            ).rowcount
            if added == 0:
                raise NothingToTag()  # rolls the new run back
        run = self.get(run_id)
        assert run is not None
        return run

    def get(self, run_id: int) -> RunRow | None:
        rows = self._db.query("SELECT * FROM tagging_runs WHERE id = ?", (run_id,))
        return _run(rows[0]) if rows else None

    def active(self) -> RunRow | None:
        rows = self._db.query(f"SELECT * FROM tagging_runs WHERE status IN ({_marks(ACTIVE_RUN_STATUSES)}) ORDER BY id DESC LIMIT 1", ACTIVE_RUN_STATUSES)
        return _run(rows[0]) if rows else None

    def latest(self) -> RunRow | None:
        rows = self._db.query("SELECT * FROM tagging_runs ORDER BY id DESC LIMIT 1")
        return _run(rows[0]) if rows else None

    def counts(self, run_id: int) -> dict[ItemState, int]:
        found = {row["state"]: row["n"] for row in self._db.query("SELECT state, COUNT(*) AS n FROM tagging_run_items WHERE run_id = ? GROUP BY state", (run_id,))}
        return {state: found.get(state, 0) for state in ITEM_STATES}

    def failures(self, run_id: int, limit: int) -> list[FailureRow]:
        """The files that failed, the latest first."""
        rows = self._db.query(
            "SELECT i.file_id AS file_id, f.path AS path, i.message AS message FROM tagging_run_items i LEFT JOIN tagging_files f ON f.id = i.file_id "
            "WHERE i.run_id = ? AND i.state = ? ORDER BY i.updated_at DESC, i.file_id DESC LIMIT ?",
            (run_id, ITEM_FAILED, limit),
        )
        return [FailureRow(file_id=row["file_id"], path=row["path"], message=row["message"] or "") for row in rows]

    def is_running(self, file_id: int) -> bool:
        """Whether some run is tagging the file right now."""
        return bool(self._db.query("SELECT 1 FROM tagging_run_items WHERE file_id = ? AND state = ? LIMIT 1", (file_id, ITEM_RUNNING)))

    # ---- changing the run's status ------------------------------------------------------------------------------------

    def change_status(self, run_id: int, *, only_from: RunStatus, to: RunStatus, message: str | None = None) -> bool:
        """Move the run from one status to another, clearing or setting its message. False, changing nothing, when it is not in the first."""
        return self._db.execute("UPDATE tagging_runs SET status = ?, message = ? WHERE id = ? AND status = ?", (to, message, run_id, only_from)).rowcount > 0

    def stop(self, run_id: int, now: str) -> bool:
        """End the run: its queued files are skipped (files running now are left to finish). False, changing nothing, when it is not active."""
        with self._db.transaction() as conn:
            changed = conn.execute(
                f"UPDATE tagging_runs SET status = ?, finished_at = ? WHERE id = ? AND status IN ({_marks(ACTIVE_RUN_STATUSES)})", (RUN_STOPPED, now, run_id, *ACTIVE_RUN_STATUSES)
            ).rowcount
            if changed:
                conn.execute("UPDATE tagging_run_items SET state = ?, updated_at = ? WHERE run_id = ? AND state = ?", (ITEM_SKIPPED, now, run_id, ITEM_QUEUED))
            return changed > 0

    def finish_if_idle(self, run_id: int, now: str) -> bool:
        """Mark an active run finished when no file of it is queued or running."""
        with self._db.transaction() as conn:
            busy = conn.execute("SELECT 1 FROM tagging_run_items WHERE run_id = ? AND state IN (?, ?) LIMIT 1", (run_id, ITEM_QUEUED, ITEM_RUNNING)).fetchone()
            if busy:
                return False
            return conn.execute(
                f"UPDATE tagging_runs SET status = ?, finished_at = ? WHERE id = ? AND status IN ({_marks(ACTIVE_RUN_STATUSES)})", (RUN_FINISHED, now, run_id, *ACTIVE_RUN_STATUSES)
            ).rowcount > 0

    # ---- the files ----------------------------------------------------------------------------------------------------

    def claim_next(self) -> Claimed | None:
        """Take the oldest queued file of the running run and mark it running. None when the run is paused or nothing is queued."""
        with self._db.transaction() as conn:
            run = conn.execute("SELECT id FROM tagging_runs WHERE status = ? ORDER BY id DESC LIMIT 1", (RUN_RUNNING,)).fetchone()
            if run is None:
                return None
            item = conn.execute(
                "SELECT file_id FROM tagging_run_items WHERE run_id = ? AND state = ? ORDER BY file_id LIMIT 1", (run["id"], ITEM_QUEUED)
            ).fetchone()
            if item is None:
                return None
            conn.execute("UPDATE tagging_run_items SET state = ? WHERE run_id = ? AND file_id = ?", (ITEM_RUNNING, run["id"], item["file_id"]))
            return Claimed(run_id=run["id"], file_id=item["file_id"])

    def record(self, claimed: Claimed, state: ItemState, message: str | None, now: str) -> None:
        self._db.execute(
            "UPDATE tagging_run_items SET state = ?, message = ?, updated_at = ? WHERE run_id = ? AND file_id = ?", (state, message, now, claimed.run_id, claimed.file_id)
        )

    def requeue_running(self, now: str) -> None:
        """Files that were running when the app stopped go back to the queue; those of a run that had already ended are skipped instead."""
        with self._db.transaction() as conn:
            for state, in_active_run in ((ITEM_QUEUED, True), (ITEM_SKIPPED, False)):
                conn.execute(
                    f"UPDATE tagging_run_items SET state = ?, updated_at = ? WHERE state = ? AND run_id {'IN' if in_active_run else 'NOT IN'} "
                    f"(SELECT id FROM tagging_runs WHERE status IN ({_marks(ACTIVE_RUN_STATUSES)}))",
                    (state, now, ITEM_RUNNING, *ACTIVE_RUN_STATUSES),
                )


def _marks(values: tuple[str, ...]) -> str:
    return ",".join("?" * len(values))
