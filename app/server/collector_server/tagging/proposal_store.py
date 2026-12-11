from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from collector_server.shared.database import Database


@dataclass(frozen=True)
class FileProposal:
    """A new tag the model proposed for one file: the wording, how sure it was, and the id of the tag it suggested rewriting to (if any)."""

    name: str
    confidence: float
    suggested_tag_id: int | None


def create_proposal_tables(db: Database) -> None:
    """Make the tables for proposed tags if they are not there. Safe to run on a database that already has them.

    A proposal is a name; it exists for as long as any file is linked to it. Each file's link keeps that file's confidence
    and suggestion. tag ids are not declared as foreign keys, as the tags table is made by TagRepository."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS tagging_proposals ("
        "name TEXT NOT NULL, file_id INTEGER NOT NULL REFERENCES tagging_files(id), confidence REAL NOT NULL, suggested_tag_id INTEGER, "
        "PRIMARY KEY (name, file_id))"
    )
    db.execute("CREATE INDEX IF NOT EXISTS tagging_proposals_by_file ON tagging_proposals (file_id)")
    db.execute("CREATE TABLE IF NOT EXISTS rejected_proposals (name TEXT PRIMARY KEY)")


def replace_file_proposals(conn: sqlite3.Connection, file_id: int, proposals: Sequence[FileProposal]) -> None:
    """Make these the file's proposals, in the transaction the caller holds open, so a proposal no other file has is gone."""
    conn.execute("DELETE FROM tagging_proposals WHERE file_id = ?", (file_id,))
    conn.executemany(
        "INSERT INTO tagging_proposals (name, file_id, confidence, suggested_tag_id) VALUES (?, ?, ?, ?)",
        [(p.name, file_id, p.confidence, p.suggested_tag_id) for p in proposals],
    )
