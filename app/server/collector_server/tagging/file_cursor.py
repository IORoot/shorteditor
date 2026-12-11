from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Literal

SortKey = Literal["name", "dateAdded", "size", "status", "tagCount"]
SORT_KEYS: tuple[SortKey, ...] = ("name", "dateAdded", "size", "status", "tagCount")
DEFAULT_SORT: SortKey = "dateAdded"  # the file's id, so the default list is newest first
DIRECTIONS: tuple[str, ...] = ("asc", "desc")


class BadFileCursor(ValueError):
    """The cursor is not one this list handed out."""


@dataclass(frozen=True)
class Cursor:
    """Where a page ended: the sort, its direction, the last row's sort key and its file id. The next page starts just after it."""

    sort: SortKey
    descending: bool
    key: str | int
    file_id: int


def encode_cursor(cursor: Cursor) -> str:
    payload = {"s": cursor.sort, "d": "desc" if cursor.descending else "asc", "k": cursor.key, "i": cursor.file_id}
    return base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")


_SQLITE_MIN, _SQLITE_MAX = -(2**63), 2**63 - 1


def is_sqlite_int(value: object) -> bool:
    """A whole number SQLite can store and compare. Anything larger makes the query fail, so a cursor must not carry it."""
    return type(value) is int and _SQLITE_MIN <= value <= _SQLITE_MAX


def decode_cursor(text: str) -> Cursor:
    """The cursor a page handed out. Anything else raises BadFileCursor, including a cursor whose parts have the wrong types."""
    try:
        data = json.loads(base64.urlsafe_b64decode((text + "=" * (-len(text) % 4)).encode()).decode())
    except ValueError as error:  # bad base64, bad UTF-8 and bad JSON are all ValueErrors
        raise BadFileCursor(text) from error
    if not isinstance(data, dict) or data.get("s") not in SORT_KEYS or data.get("d") not in DIRECTIONS:
        raise BadFileCursor(text)
    key, file_id = data.get("k"), data.get("i")
    if not is_sqlite_int(file_id) or not (isinstance(key, str) if data["s"] == "name" else is_sqlite_int(key)):
        raise BadFileCursor(text)
    return Cursor(sort=data["s"], descending=data["d"] == "desc", key=key, file_id=file_id)
