"""Rewrites every stored path when a batch moves from one root to another.

A move changes the batch's input folder and output folder. Every record that holds a path under one of those roots is
rewritten in one place here, so no record is missed. Each column that can hold a path is listed in PATH_COLUMNS with how
it stores it. Each other column is listed in NOT_PATH_COLUMNS with the reason it holds no path. A column in neither list
fails the test that reads back the schema, so a new path column cannot slip past the rewrite.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence

from collector_server.shared.database import Database

_log = logging.getLogger(__name__)

Move = tuple[str, str]  # (old root, new root)

# "table.column": "path" is one plain path string; "json" is JSON text that holds paths anywhere inside it (keys included).
PATH_COLUMNS: dict[str, str] = {
    "production_batches.input_folder": "path",
    "production_batches.output_root": "path",
    "production_batches.watch_waiting": "json",
    "production_cards.folder": "path",
    "production_cards.output": "json",
    "production_cards.stages": "json",
    "production_cards.blocked_items": "json",
    "production_cards.overrides": "json",
    "production_cards.steps_used": "json",
    "production_batch_seen.folder": "path",
    "production_exports.source_folder": "path",
    "production_exports.trims": "json",
    "production_cleanups.root": "path",
    "production_cleanups.path": "path",
}

# Path columns that belong to a watch, not to the batch being moved. A move never rewrites them, even when they sit under a moved root.
UNMOVED_PATH_COLUMNS: dict[str, str] = {
    "production_watches.parent_folder": "a watch's folder, not the moved batch's",
    "production_watches.output_root": "a watch's output folder, not the moved batch's",
    "production_watches.waiting": "folders a watch has yet to make batches from",
    "production_watch_seen.folder_path": "a folder a watch has already seen",
}

NOT_PATH_COLUMNS: dict[str, str] = {
    "production_batches.id": "id",
    "production_batches.name": "display name",
    "production_batches.steps": "pipeline step keys and settings, no paths",
    "production_batches.run_on": "worker id",
    "production_batches.created_at": "timestamp",
    "production_batches.pipeline_id": "id",
    "production_batches.mode": "batch mode",
    "production_batches.folder_pattern": "folder name pattern, not a path",
    "production_batches.auto_run": "flag",
    "production_batches.folder_template": "folder name template, not a path",
    "production_batches.ignore_subfolders": "flag",
    "production_batches.watching": "flag",
    "production_batches.watch_interval_minutes": "number",
    "production_batches.watch_settle_minutes": "number",
    "production_batches.watch_max_per_check": "number",
    "production_batches.watch_last_checked_at": "timestamp",
    "production_batches.watch_last_error": "message text",
    "production_runs.id": "id",
    "production_runs.batch_id": "id",
    "production_runs.number": "run number",
    "production_runs.created_at": "timestamp",
    "production_cards.id": "id",
    "production_cards.batch_id": "id",
    "production_cards.run_id": "id",
    "production_cards.number": "card number",
    "production_cards.status": "card state",
    "production_cards.stage_index": "stage position",
    "production_cards.stage_key": "stage key",
    "production_cards.blocked_reason": "message text",
    "production_cards.blocked_choices": "cut-point choices, not paths",
    "production_cards.error": "message text",
    "production_cards.created_at": "timestamp",
    "production_cards.started_at": "timestamp",
    "production_cards.finished_at": "timestamp",
    "production_cards.pipeline_id": "id",
    "production_cards.resume_at": "stage position",
    "production_cards.waiting_worker": "worker id",
    "production_cards.waiting_reason": "message text",
    "production_cards.split_of": "id",
    "production_cards.part_number": "number",
    "production_cards.part_count": "number",
    "production_cards.worker_id": "worker id",
    "production_cards.work_folder": "a folder on the worker, not under a batch root",
    "production_logs.id": "id",
    "production_logs.card_id": "id",
    "production_logs.kind": "log kind",
    "production_logs.at": "timestamp",
    "production_logs.text": "free-text log line; paths in it are not stored as paths",
    "production_exports.id": "id",
    "production_exports.card_id": "id",
    "production_exports.batch_id": "id",
    "production_exports.batch_name": "display name",
    "production_exports.card_number": "card number",
    "production_exports.sha256": "hash",
    "production_exports.status": "export state",
    "production_exports.media_id": "Postiz media id",
    "production_exports.queue_id": "Postiz queue id",
    "production_exports.pipeline_id": "id",
    "production_exports.folder": "Postiz folder id, not a local path",
    "production_exports.post_type": "post type",
    "production_exports.caption": "text",
    "production_exports.message": "text",
    "production_exports.created_at": "timestamp",
    "production_exports.updated_at": "timestamp",
    "production_exports.kind": "export kind",
    "production_exports.post_ids": "Postiz post ids",
    "production_exports.post_states": "Postiz post states",
    "production_exports.replaces_id": "id",
    "production_exports.group_id": "Postiz group id",
    "production_exports.source": "source video name, not a path",
    "production_workers.id": "worker id",
    "production_workers.name": "display name",
    "production_workers.kind": "worker kind",
    "production_workers.addresses": "network addresses",
    "production_workers.ssh_user": "login name",
    "production_workers.port": "port",
    "production_workers.ffmpeg_path": "the worker's own ffmpeg binary, not under a batch root",
    "production_workers.ffprobe_path": "the worker's own ffprobe binary, not under a batch root",
    "production_workers.position": "order",
    "production_workers.last_address": "network address",
    "production_workers.last_checked_at": "timestamp",
    "production_workers.last_check_result": "text",
    "production_workers.concurrency": "number",
    "production_workers.work_folder": "a folder on the worker, not under a batch root",
    "production_batch_seen.batch_id": "id",
    "production_batch_seen.seen_at": "timestamp",
    "production_batch_seen.folder_id": "Postiz folder id, not a local path",
    "production_cleanups.id": "id",
    "production_cleanups.disk": "worker id",
    "production_cleanups.batch_id": "id",
    "production_watches.id": "id",
    "production_watches.name": "display name",
    "production_watches.pattern": "folder name pattern, not a path",
    "production_watches.name_template": "name template, not a path",
    "production_watches.steps": "pipeline step keys and settings, no paths",
    "production_watches.run_on": "worker id",
    "production_watches.interval_minutes": "number",
    "production_watches.settle_minutes": "number",
    "production_watches.max_per_check": "number",
    "production_watches.enabled": "flag",
    "production_watches.created_at": "timestamp",
    "production_watches.last_checked_at": "timestamp",
    "production_watches.last_error": "message text",
    "production_watches.created_total": "number",
    "production_watches.pipeline_id": "id",
    "production_watch_seen.watch_id": "id",
    "production_watch_seen.seen_at": "timestamp",
}


def _owned_by(table: str, batch_id: int) -> tuple[str, tuple]:
    """The WHERE clause and parameters that pick the rows of `table` belonging to the moved batch. Batches often share an output
    root, so a cleanup is owned by the batch it was recorded for, never by the folder it sits in."""
    if table == "production_batches":
        return "id = ?", (batch_id,)
    return "batch_id = ?", (batch_id,)


def rewrite_path(path: str, old_root: str, new_root: str) -> str:
    """Maps a path under old_root to the same path under new_root. A path outside old_root is returned as it is.

    Only whole path segments match: /Volumes/clips2 is not under /Volumes/clips.
    """
    old = old_root.rstrip("/")
    new = new_root.rstrip("/")
    if path == old:
        return new
    if path.startswith(old + "/"):
        return new + path[len(old):]
    return path


def move_for(path: str, moves: Sequence[Move]) -> Move | None:
    """The move whose old root holds the path, the longest root winning when roots are nested. None when no old root holds it."""
    matches = [(old, new) for old, new in moves if path == old.rstrip("/") or path.startswith(old.rstrip("/") + "/")]
    return max(matches, key=lambda move: len(move[0].rstrip("/"))) if matches else None


def rewrite_by_moves(path: str, moves: Sequence[Move]) -> str:
    """Rewrites a path under the move whose old root is the longest match, so nested roots pick the inner one."""
    move = move_for(path, moves)
    return path if move is None else rewrite_path(path, *move)


def _walk(value, moves: Sequence[Move]):
    if isinstance(value, str):
        return rewrite_by_moves(value, moves)
    if isinstance(value, list):
        return [_walk(item, moves) for item in value]
    if isinstance(value, dict):
        return {_walk(key, moves): _walk(item, moves) for key, item in value.items()}
    return value


def _rewrite_value(value: str, kind: str, moves: Sequence[Move]) -> str:
    if kind == "path":
        return rewrite_by_moves(value, moves)
    parsed = json.loads(value)
    walked = _walk(parsed, moves)
    return value if walked == parsed else json.dumps(walked)


def rewrite_stored_paths(db: Database, moves: Sequence[Move], batch_id: int) -> None:
    """Rewrites the stored paths of one batch, in every batch-owned column listed in PATH_COLUMNS, under the given moves. Rows that
    belong to another batch or a watch are not read or written, even when they sit under a moved root. A row that does not
    change is not written. A cleanup row with no owner (batch_id 0, from before cleanups recorded their batch) is left alone and
    logged, since no batch can be shown to own it."""
    by_table: dict[str, list[str]] = {}
    for key in PATH_COLUMNS:
        table, column = key.split(".")
        by_table.setdefault(table, []).append(column)
    for table, columns in by_table.items():
        where, params = _owned_by(table, batch_id)
        # every column of a row is read before any is written, so a cleanup's root and path are both matched by the same scope
        for row in db.query(f"SELECT rowid AS rid, {', '.join(columns)} FROM {table} WHERE {where}", params):
            changes = {}
            for column in columns:
                value = row[column]
                if value is None:
                    continue
                new_value = _rewrite_value(value, PATH_COLUMNS[f"{table}.{column}"], moves)
                if new_value != value:
                    changes[column] = new_value
            if changes:
                assignments = ", ".join(f"{column} = ?" for column in changes)
                db.execute(f"UPDATE {table} SET {assignments} WHERE rowid = ?", (*changes.values(), row["rid"]))
    unowned = [row["path"] for row in db.query("SELECT path FROM production_cleanups WHERE batch_id = 0") if move_for(row["path"], moves)]
    if unowned:
        _log.warning("%d cleanup row(s) with no owner sit under a moved root and were left alone by the move of batch %s: %s", len(unowned), batch_id, unowned)
