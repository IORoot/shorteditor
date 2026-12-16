from __future__ import annotations

import json
import os
from typing import get_args

from collector_server.shared.database import Database

from .models import DEFAULT_FOLDER_TEMPLATE, NORMAL_MODE, Batch, BatchMode, LogKind, Pass, PassStatus, Run, StageRun
from .pieces import VideoData
from .stage_api import StageStep

_PASS_FIELDS = {
    "status", "stage_index", "stage_key", "blocked_reason", "blocked_choices",
    "overrides", "error", "output", "started_at", "finished_at", "steps_used", "blocked_items", "stages", "resume_at", "pipeline_id", "waiting_worker", "waiting_reason",
    "split_of", "part_number", "part_count", "work_folder", "worker_id", "copy_times",
}
_NOTE = "batch"  # the log kind of a note about the card's batch
_JSON_FIELDS = {"blocked_choices", "blocked_items", "overrides", "output", "steps_used", "stages", "copy_times"}


def folder_id(path: str) -> str | None:
    """The filesystem's id for a folder, which stays with it when it is moved. None when there is nothing at the path."""
    try:
        return str(os.stat(path).st_ino)
    except (FileNotFoundError, NotADirectoryError):
        return None


class BatchRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create(self, name: str, input_folder: str, pipeline_id: int | None, steps: list[StageStep], run_on: str, output_root: str, now: str,
               folder_pattern: str | None = None, auto_run: bool = True, folder_template: str = DEFAULT_FOLDER_TEMPLATE,
               ignore_subfolders: bool = False, watching: bool = False, watch_interval_minutes: int = 5, watch_settle_minutes: int = 10,
               watch_max_per_check: int = 20, mode: BatchMode = NORMAL_MODE) -> Batch:
        cursor = self._db.execute(
            "INSERT INTO production_batches (name, input_folder, pipeline_id, steps, run_on, output_root, created_at, folder_pattern, auto_run, folder_template, ignore_subfolders, "
            "watching, watch_interval_minutes, watch_settle_minutes, watch_max_per_check, mode) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (name, input_folder, pipeline_id, json.dumps([step.model_dump() for step in steps]), run_on, output_root, now, folder_pattern, int(auto_run), folder_template, int(ignore_subfolders),
             int(watching), watch_interval_minutes, watch_settle_minutes, watch_max_per_check, mode),
        )
        return self.get(cursor.lastrowid)  # type: ignore[return-value]

    def get(self, batch_id: int) -> Batch | None:
        rows = self._db.query("SELECT * FROM production_batches WHERE id = ?", (batch_id,))
        return self._batch(rows[0]) if rows else None

    def delete(self, batch_id: int) -> None:
        self._db.execute("DELETE FROM production_batches WHERE id = ?", (batch_id,))

    def update(self, batch_id: int, **fields: str) -> None:
        """Only the name, the input and output folders, the folder name, the auto run flag and the worker can be changed in place."""
        unknown = set(fields) - {"name", "input_folder", "output_root", "folder_template", "auto_run", "run_on", "mode", "watching", "watch_interval_minutes", "watch_settle_minutes", "watch_max_per_check"}
        if unknown:
            raise ValueError(f"Cannot update {', '.join(sorted(unknown))}")
        assignments = ", ".join(f"{name} = ?" for name in fields)
        self._db.execute(f"UPDATE production_batches SET {assignments} WHERE id = ?", (*fields.values(), batch_id))

    def record_watch_check(self, batch_id: int, at: str, error: str | None, waiting: list[str]) -> None:
        self._db.execute("UPDATE production_batches SET watch_last_checked_at = ?, watch_last_error = ?, watch_waiting = ? WHERE id = ?", (at, error, json.dumps(waiting), batch_id))

    def seen(self, batch_id: int) -> dict[str, str | None]:
        """Folders the batch's watch has dealt with (a card was made for them, or they were skipped on purpose), each with the
        folder's id at the time, so a different folder made later under the same name can be told apart."""
        return {row["folder"]: row["folder_id"] for row in self._db.query("SELECT folder, folder_id FROM production_batch_seen WHERE batch_id = ?", (batch_id,))}

    def mark_seen(self, batch_id: int, folders: list[str], at: str) -> None:
        self._db.executemany(
            "INSERT INTO production_batch_seen (batch_id, folder, seen_at, folder_id) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (batch_id, folder) DO UPDATE SET seen_at = excluded.seen_at, folder_id = excluded.folder_id",
            [(batch_id, folder, at, folder_id(folder)) for folder in folders])

    def unmark_seen(self, batch_id: int, folder: str) -> None:
        """Forgets that the watch dealt with a folder, so a folder made again there is picked up."""
        self._db.execute("DELETE FROM production_batch_seen WHERE batch_id = ? AND folder = ?", (batch_id, folder))

    def set_pipeline(self, batch_id: int, pipeline_id: int) -> None:
        self._db.execute("UPDATE production_batches SET pipeline_id = ? WHERE id = ?", (pipeline_id, batch_id))

    def by_pipeline(self, pipeline_id: int) -> list[Batch]:
        return [self._batch(row) for row in self._db.query("SELECT * FROM production_batches WHERE pipeline_id = ? ORDER BY id", (pipeline_id,))]

    def list(self) -> list[Batch]:
        return [self._batch(row) for row in self._db.query("SELECT * FROM production_batches ORDER BY id")]

    @staticmethod
    def _batch(row) -> Batch:  # noqa: ANN001
        return Batch(
            id=row["id"], name=row["name"], input_folder=row["input_folder"], run_on=row["run_on"], mode=row["mode"],
            pipeline_id=row["pipeline_id"], steps=[StageStep(**step) for step in json.loads(row["steps"])],
            output_root=row["output_root"], folder_template=row["folder_template"], created_at=row["created_at"], folder_pattern=row["folder_pattern"],
            auto_run=bool(row["auto_run"]), ignore_subfolders=bool(row["ignore_subfolders"]),
            watching=bool(row["watching"]), watch_interval_minutes=row["watch_interval_minutes"], watch_settle_minutes=row["watch_settle_minutes"],
            watch_max_per_check=row["watch_max_per_check"], watch_last_checked_at=row["watch_last_checked_at"], watch_last_error=row["watch_last_error"],
            watch_waiting=json.loads(row["watch_waiting"]),
        )


class RunRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create(self, batch_id: int, now: str) -> Run:
        cursor = self._db.execute(
            "INSERT INTO production_runs (batch_id, number, created_at) "
            "VALUES (?, (SELECT COALESCE(MAX(number), 0) + 1 FROM production_runs WHERE batch_id = ?), ?)",
            (batch_id, batch_id, now),
        )
        return self.get(cursor.lastrowid)  # type: ignore[return-value]

    def get(self, run_id: int) -> Run | None:
        rows = self._db.query("SELECT * FROM production_runs WHERE id = ?", (run_id,))
        return self._run(rows[0]) if rows else None

    def latest(self, batch_id: int) -> Run | None:
        rows = self._db.query("SELECT * FROM production_runs WHERE batch_id = ? ORDER BY number DESC LIMIT 1", (batch_id,))
        return self._run(rows[0]) if rows else None

    def for_batch(self, batch_id: int) -> list[Run]:
        return [self._run(row) for row in self._db.query("SELECT * FROM production_runs WHERE batch_id = ? ORDER BY number", (batch_id,))]

    def delete_except(self, batch_id: int, keep_run_id: int) -> None:
        """Removes the batch's other runs. Their cards and logs go with them; output files on disk stay."""
        self._db.execute("DELETE FROM production_runs WHERE batch_id = ? AND id != ?", (batch_id, keep_run_id))

    @staticmethod
    def _run(row) -> Run:  # noqa: ANN001
        return Run(id=row["id"], batch_id=row["batch_id"], number=row["number"], created_at=row["created_at"])


class PassRepository:
    """The cards of production. A card is one folder of work in a run; the name 'pass' stays in the code."""

    def __init__(self, db: Database) -> None:
        self._db = db

    @property
    def db(self) -> Database:
        return self._db

    def create(self, batch_id: int, now: str, overrides: dict[str, dict] | None = None, *, run_id: int | None = None, folder: str = "",
               status: str = "queued") -> Pass:
        """A card made without a run goes into a new run of its own, so it is still on the board."""
        if run_id is None:
            run_id = RunRepository(self._db).create(batch_id, now).id
        cursor = self._db.execute(
            "INSERT INTO production_cards (batch_id, run_id, folder, number, overrides, created_at, status) "
            "VALUES (?, ?, ?, (SELECT COALESCE(MAX(number), 0) + 1 FROM production_cards WHERE batch_id = ?), ?, ?, ?)",
            (batch_id, run_id, folder, batch_id, json.dumps(overrides or {}), now, status),
        )
        return self.get(cursor.lastrowid)  # type: ignore[return-value]

    def get(self, pass_id: int) -> Pass | None:
        rows = self._db.query("SELECT * FROM production_cards WHERE id = ?", (pass_id,))
        return self._pass(rows[0]) if rows else None

    def folders(self) -> list[str]:
        """The folder of every card in the database."""
        return [row["folder"] for row in self._db.query("SELECT DISTINCT folder FROM production_cards WHERE folder != ''")]

    def for_batch(self, batch_id: int) -> list[Pass]:
        return self._many("SELECT * FROM production_cards WHERE batch_id = ? ORDER BY number", (batch_id,))

    def for_run(self, run_id: int) -> list[Pass]:
        return self._many("SELECT * FROM production_cards WHERE run_id = ? ORDER BY number", (run_id,))

    def children(self, pass_id: int) -> list[Pass]:
        """The part cards a split made from this card, in part order."""
        return self._many("SELECT * FROM production_cards WHERE split_of = ? ORDER BY part_number", (pass_id,))

    def delete(self, pass_id: int) -> None:
        self._db.execute("DELETE FROM production_cards WHERE id = ?", (pass_id,))  # its logs go with it; output files stay

    def queued(self) -> list[Pass]:
        # Split parts go first, in the order their splits started (the first card's start), then part order: a split's parts
        # run one after another and do not wait behind other videos. Every other card is oldest first, and a card put back in
        # the queue after a block keeps its place.
        return self._many(
            "SELECT p.* FROM production_cards p LEFT JOIN production_cards f ON f.id = p.split_of "
            "WHERE p.status = 'queued' "
            "ORDER BY CASE WHEN p.split_of IS NULL THEN 1 ELSE 0 END, f.started_at, p.split_of, p.part_number, p.id"
        )

    def running(self) -> list[Pass]:
        return self._many("SELECT * FROM production_cards WHERE status = 'running' ORDER BY id")

    def update(self, pass_id: int, only_if_status: PassStatus | None = None, **fields) -> Pass | None:  # noqa: ANN003
        """Change a pass. With only_if_status the change is applied only while the pass is still in that
        status (returns None otherwise), so two threads cannot overwrite each other's decision."""
        unknown = set(fields) - _PASS_FIELDS
        if unknown:
            raise ValueError(f"Cannot update {', '.join(sorted(unknown))}")
        if "status" in fields and fields["status"] not in get_args(PassStatus):
            raise ValueError(f"Unknown status {fields['status']}")
        if fields:
            values = [self._encode(name, value) for name, value in fields.items()]
            assignments = ", ".join(f"{name} = ?" for name in fields)
            guard, extra = (" AND status = ?", (only_if_status,)) if only_if_status else ("", ())
            cursor = self._db.execute(f"UPDATE production_cards SET {assignments} WHERE id = ?{guard}", (*values, pass_id, *extra))
            if cursor.rowcount == 0 and only_if_status:
                return None
        updated = self.get(pass_id)
        if updated is None:
            raise KeyError(pass_id)
        return updated

    @staticmethod
    def _encode(name: str, value):  # noqa: ANN001, ANN205
        if name == "output":
            return value.model_dump_json() if value is not None else None
        return json.dumps(value) if name in _JSON_FIELDS else value

    def _many(self, sql: str, params=()) -> list[Pass]:  # noqa: ANN001
        return [self._pass(row) for row in self._db.query(sql, params)]

    @staticmethod
    def _pass(row) -> Pass:  # noqa: ANN001
        return Pass(
            id=row["id"], batch_id=row["batch_id"], run_id=row["run_id"], folder=row["folder"], number=row["number"], status=row["status"],
            stage_index=row["stage_index"], stage_key=row["stage_key"], blocked_reason=row["blocked_reason"],
            blocked_choices=json.loads(row["blocked_choices"]), blocked_items=json.loads(row["blocked_items"]), overrides=json.loads(row["overrides"]),
            steps_used=[StageStep(**step) for step in json.loads(row["steps_used"])],
            stages=[StageRun(**stage) for stage in json.loads(row["stages"])],
            copy_times=json.loads(row["copy_times"]),
            resume_at=row["resume_at"], pipeline_id=row["pipeline_id"], waiting_worker=row["waiting_worker"], waiting_reason=row["waiting_reason"],
            split_of=row["split_of"], part_number=row["part_number"], part_count=row["part_count"], work_folder=row["work_folder"], worker_id=row["worker_id"],
            error=row["error"], output=VideoData.model_validate_json(row["output"]) if row["output"] else None,
            created_at=row["created_at"], started_at=row["started_at"], finished_at=row["finished_at"],
        )


class LogRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add_many(self, pass_id: int, kind: LogKind, rows: list[tuple[str, str]]) -> None:
        """rows are (time, text) pairs."""
        self._db.executemany(
            "INSERT INTO production_logs (card_id, kind, at, text) VALUES (?, ?, ?, ?)", [(pass_id, kind, at, text) for at, text in rows]
        )

    def add_note(self, pass_id: int, at: str, text: str) -> None:
        """A line about the card's batch. It reads as part of the pipeline log, and stays when the card runs again."""
        self._db.execute("INSERT INTO production_logs (card_id, kind, at, text) VALUES (?, ?, ?, ?)", (pass_id, _NOTE, at, text))

    def clear(self, pass_id: int) -> None:
        self._db.execute("DELETE FROM production_logs WHERE card_id = ? AND kind != ?", (pass_id, _NOTE))

    def for_pass(self, pass_id: int, kind: LogKind) -> list[str]:
        return [at_text[1] for at_text in self.entries(pass_id, kind)]

    def entries(self, pass_id: int, kind: LogKind) -> list[tuple[str, str]]:
        """(time, text) pairs in the order they were written."""
        kinds = (kind, _NOTE if kind == "pipeline" else kind)
        rows = self._db.query("SELECT at, text FROM production_logs WHERE card_id = ? AND kind IN (?, ?) ORDER BY id", (pass_id, *kinds))
        return [(row["at"], row["text"]) for row in rows]
