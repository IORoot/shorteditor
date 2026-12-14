from __future__ import annotations

import sqlite3
import json
from datetime import datetime

from ..shared.database import Database
from .domain import CollectorRecord
from .models import CollectorConfig, FilterGroup, ScheduleDraft


def _to_record(row: sqlite3.Row) -> CollectorRecord:
    weekdays = [int(day) for day in row["weekdays"].split(",") if day]
    last_slot = datetime.fromisoformat(row["last_slot"]) if row["last_slot"] else None
    return CollectorRecord(
        id=row["id"],
        name=row["name"],
        source=row["source"],
        transfer=row["transfer"],
        enabled=bool(row["enabled"]),
        active=bool(row["active"]),
        kind=row["kind"],
        time=row["time"],
        weekdays=weekdays,
        day_of_month=row["day_of_month"],
        cron=row["cron"],
        last_slot=last_slot,
        source_type=_stored_source_type(row["source_type"]),
        worker_id=row["worker_id"],
        output_folder=row["output_folder"],
        folder_template=row["folder_template"],
        group_by="none" if row["group_by"] == "window" else row["group_by"],
        suffix=row["suffix"],
        filters=[FilterGroup.model_validate(group) for group in json.loads(row["filters"])],
        date_source=_stored_source(row["date_sources"]),
        filename_pattern=row["filename_pattern"],
        mode=row["mode"],
        poll_seconds=row["poll_seconds"],
        settle_seconds=row["settle_seconds"],
        max_files=row["max_files"],
    )


class CollectorRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, name: str, source: str, transfer: str = "move") -> CollectorRecord:
        cursor = self._db.execute(
            "INSERT INTO collectors (name, source, transfer) VALUES (?, ?, ?)", (name, source, transfer)
        )
        record = self.get(int(cursor.lastrowid or 0))
        assert record is not None
        return record

    def delete(self, collector_id: int, now: datetime) -> bool:
        """Moves the collector with its runs and their moves to the trash, so restore can bring them back. Callers check that no run is in progress."""
        record = self.get(collector_id)
        if record is None:
            return False
        collector = self._db.query("SELECT * FROM collectors WHERE id = ?", (collector_id,))[0]
        runs = self._db.query("SELECT * FROM runs WHERE collector_id = ? ORDER BY id", (collector_id,))
        moves = self._db.query("SELECT moves.* FROM moves JOIN runs ON runs.id = moves.run_id WHERE runs.collector_id = ? ORDER BY moves.id", (collector_id,))
        payload = {
            "collector": dict(collector),
            "runs": [dict(row) for row in runs],
            "moves": [dict(row) for row in moves],
        }
        self._db.execute(
            "INSERT OR REPLACE INTO deleted_collectors (collector_id, deleted_at, payload) VALUES (?, ?, ?)",
            (collector_id, now.isoformat(), json.dumps(payload)),
        )
        self._db.execute("DELETE FROM moves WHERE run_id IN (SELECT id FROM runs WHERE collector_id = ?)", (collector_id,))
        self._db.execute("DELETE FROM runs WHERE collector_id = ?", (collector_id,))
        self._db.execute("DELETE FROM collectors WHERE id = ?", (collector_id,))
        return True

    def restore(self, collector_id: int) -> CollectorRecord | None:
        """Puts a trashed collector back under its own id, with its runs and moves. None when it is not in the trash.
        Raises ValueError when another collector already has the id."""
        rows = self._db.query("SELECT payload FROM deleted_collectors WHERE collector_id = ?", (collector_id,))
        if not rows:
            return None
        if self.get(collector_id) is not None:  # checked before any row is written, since each write commits on its own
            raise ValueError("Another collector already has this id")
        payload = json.loads(rows[0]["payload"])
        self._insert_row("collectors", payload["collector"])
        for run in payload["runs"]:
            self._insert_row("runs", run)
        for move in payload["moves"]:
            self._insert_row("moves", move)
        self._db.execute("DELETE FROM deleted_collectors WHERE collector_id = ?", (collector_id,))
        return self.get(collector_id)

    def _insert_row(self, table: str, row: dict) -> None:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self._db.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(row.values()))

    def add_with_config(self, config: CollectorConfig) -> CollectorRecord:
        record = self.add(config.name, config.input_folder, config.transfer)
        updated = self.update_config(record.id, config)
        assert updated is not None
        return updated

    def update_config(self, collector_id: int, config: CollectorConfig) -> CollectorRecord | None:
        self._db.execute(
            "UPDATE collectors SET name=?, source=?, transfer=?, source_type=?, worker_id=?, "
            "output_folder=?, folder_template=?, group_by=?, suffix=?, filters=?, date_sources=?, "
            "filename_pattern=? WHERE id=?",
            (
                config.name,
                config.input_folder,
                config.transfer,
                config.source_type,
                config.worker_id,
                config.output_folder,
                config.folder_template,
                config.group_by,
                config.suffix,
                json.dumps([group.model_dump(mode="json") for group in config.filters]),
                json.dumps([config.date_source]),
                config.filename_pattern,
                collector_id,
            ),
        )
        return self.get(collector_id)

    def list(self) -> list[CollectorRecord]:
        return [_to_record(row) for row in self._db.query("SELECT * FROM collectors ORDER BY id")]

    def get(self, collector_id: int) -> CollectorRecord | None:
        rows = self._db.query("SELECT * FROM collectors WHERE id = ?", (collector_id,))
        return _to_record(rows[0]) if rows else None

    def set_active(self, collector_id: int, active: bool, now: datetime) -> CollectorRecord | None:
        # Turning on starts the schedule from now, so slots missed while off don't fire at once.
        self._db.execute("UPDATE collectors SET active=?, last_slot=CASE WHEN ? THEN ? ELSE last_slot END WHERE id=?", (int(active), int(active), now.isoformat(), collector_id))
        return self.get(collector_id)

    def save_schedule(self, collector_id: int, draft: ScheduleDraft, cron: str, now: datetime) -> CollectorRecord | None:
        self._db.execute(
            "UPDATE collectors SET enabled=?, kind=?, time=?, weekdays=?, day_of_month=?, cron=?, last_slot=?, mode=?, poll_seconds=?, settle_seconds=?, max_files=? WHERE id=?",
            (
                int(draft.enabled),
                draft.kind,
                draft.time,
                ",".join(str(day) for day in sorted(set(draft.weekdays))),
                draft.day_of_month,
                cron,
                now.isoformat(),
                draft.mode,
                draft.poll_seconds,
                draft.settle_seconds,
                draft.max_files,
                collector_id,
            ),
        )
        return self.get(collector_id)

    def set_last_slot(self, collector_id: int, when: datetime) -> None:
        self._db.execute("UPDATE collectors SET last_slot=? WHERE id=?", (when.isoformat(), collector_id))


def _stored_source_type(raw: str) -> str:
    """Collectors saved with the removed Mount source are read back as local folders. One still typed as SSH (restored from the
    trash, or imported before the move to workers) reads as a worker source with no worker chosen, which saving asks the user to fix."""
    if raw == "mount":
        return "local"
    return "worker" if raw == "ssh" else raw


def _stored_source(raw: str) -> str:
    """The column used to hold a list of sources; older values map onto the single choice."""
    values = json.loads(raw) or []
    if "filename" in values:
        return "filename"
    if "created" in values:
        return "created"
    return "modified"
