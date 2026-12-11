from __future__ import annotations

import os
import sqlite3

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database

from .file_repository import APPLIED, REVIEW
from .proxy_cache import ProxyCache


class NotWaitingForReview(Exception):
    """The tag is not queued for that file: it was already approved or rejected, or never queued."""


class BadCursor(ValueError):
    """The `before` cursor is not one this queue handed out."""


class ReviewItem(CamelModel):
    file_id: int
    file_name: str
    file_path: str
    folder_path: str | None  # None when the folder has since been removed from the list
    tag_id: int
    tag_name: str
    confidence: float


class ReviewPage(CamelModel):
    items: list[ReviewItem]
    total: int
    has_more: bool


def _parse_cursor(before: str) -> tuple[int, int]:
    try:
        file_id, tag_id = before.split(":")
        return int(file_id), int(tag_id)
    except ValueError as error:
        raise BadCursor(before) from error


class ReviewQueue:
    """The tags queued for review: those stored against a file in the `review` state. Approving makes one applied; rejecting removes it.

    The queue is read newest file first, then by tag id, so a page can end inside one file's tags and the next page carries on."""

    def __init__(self, db: Database, *, proxies: ProxyCache | None = None) -> None:
        self._db = db
        self._proxies = proxies  # told which files an action may have left with nothing waiting, to remove their proxies

    def page(self, *, before: str | None = None, limit: int = 50) -> ReviewPage:
        conditions, params = ["ft.state = ?"], [REVIEW]
        if before is not None:
            file_id, tag_id = _parse_cursor(before)
            conditions.append("(ft.file_id, ft.tag_id) < (?, ?)")
            params += [file_id, tag_id]
        rows = self._db.query(
            "SELECT ft.file_id AS file_id, f.path AS path, d.path AS folder_path, ft.tag_id AS tag_id, n.name AS tag_name, ft.confidence AS confidence "
            "FROM tagging_file_tags ft JOIN tagging_files f ON f.id = ft.file_id LEFT JOIN tagging_folders d ON d.id = f.folder_id "
            "JOIN tag_names n ON n.tag_id = ft.tag_id AND n.is_primary = 1 "
            f"WHERE {' AND '.join(conditions)} ORDER BY ft.file_id DESC, ft.tag_id DESC LIMIT ?",
            (*params, limit + 1),
        )
        items = [
            ReviewItem(
                file_id=row["file_id"], file_name=os.path.basename(row["path"]), file_path=row["path"], folder_path=row["folder_path"],
                tag_id=row["tag_id"], tag_name=row["tag_name"], confidence=row["confidence"],
            )
            for row in rows[:limit]
        ]
        return ReviewPage(items=items, total=self.total(), has_more=len(rows) > limit)

    def total(self) -> int:
        return self._db.query("SELECT COUNT(*) AS n FROM tagging_file_tags WHERE state = ?", (REVIEW,))[0]["n"]

    def approve(self, file_id: int, tag_id: int) -> int:
        """Apply the queued tag, even past the tags-per-file limit. Returns how many are still queued. Raises NotWaitingForReview, changing nothing."""
        return self._act_on_one("UPDATE tagging_file_tags SET state = ?, decided = 1", (APPLIED,), file_id, tag_id)

    def reject(self, file_id: int, tag_id: int) -> int:
        """Remove the queued tag, and remember it was rejected for that file. Returns how many are still queued. Raises NotWaitingForReview, changing nothing."""
        return self._act_on_one("DELETE FROM tagging_file_tags", (), file_id, tag_id, rejecting=True)

    def approve_all(self, file_id: int | None = None) -> int:
        """Apply every queued tag, or only those of one file, in one transaction. Returns how many were applied."""
        return self._act_on_many("UPDATE tagging_file_tags SET state = ?, decided = 1", (APPLIED,), file_id)

    def reject_all(self, file_id: int | None = None) -> int:
        """Remove every queued tag, or only those of one file, in one transaction, and remember each was rejected for its file. Returns how many were removed."""
        return self._act_on_many("DELETE FROM tagging_file_tags", (), file_id, rejecting=True)

    def _act_on_one(self, statement: str, params: tuple[object, ...], file_id: int, tag_id: int, *, rejecting: bool = False) -> int:
        with self._db.transaction() as conn:
            if rejecting:
                _remember_rejections(conn, "WHERE file_id = ? AND tag_id = ? AND state = ?", (file_id, tag_id, REVIEW))
            changed = conn.execute(f"{statement} WHERE file_id = ? AND tag_id = ? AND state = ?", (*params, file_id, tag_id, REVIEW)).rowcount
        if changed == 0:
            raise NotWaitingForReview()
        self._release([file_id])
        return self.total()

    def _act_on_many(self, statement: str, params: tuple[object, ...], file_id: int | None, *, rejecting: bool = False) -> int:
        where, extra = ("WHERE state = ?", (REVIEW,)) if file_id is None else ("WHERE state = ? AND file_id = ?", (REVIEW, file_id))
        with self._db.transaction() as conn:
            affected = [row["file_id"] for row in conn.execute(f"SELECT DISTINCT file_id FROM tagging_file_tags {where}", extra).fetchall()]
            if rejecting:
                _remember_rejections(conn, where, extra)
            changed = conn.execute(f"{statement} {where}", (*params, *extra)).rowcount
        self._release(affected)
        return changed

    def _release(self, file_ids: list[int]) -> None:
        if self._proxies is not None:
            self._proxies.release_if_settled(file_ids)


def _remember_rejections(conn: sqlite3.Connection, where: str, params: tuple[object, ...]) -> None:
    """Record the queued tags about to be removed as rejected for their files, in the transaction the caller holds open."""
    conn.execute(f"INSERT OR IGNORE INTO tagging_file_rejections (file_id, tag_id) SELECT file_id, tag_id FROM tagging_file_tags {where}", params)
