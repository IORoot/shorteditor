from __future__ import annotations

from collector_server.shared.database import Database

_TABLES = """
CREATE TABLE IF NOT EXISTS templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    shape TEXT NOT NULL,
    layers TEXT NOT NULL DEFAULT '[]'
);
"""


def ensure_schema(db: Database) -> None:
    for statement in _TABLES.split(";"):
        if statement.strip():
            db.execute(statement)
