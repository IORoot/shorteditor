from __future__ import annotations

import json
from collections.abc import Callable

from collector_server.shared.database import Database

from .models import ExportPost, ExportPostState, ExportRecord

_FIELDS = {"status", "media_id", "queue_id", "pipeline_id", "folder", "post_type", "caption", "message", "kind", "post_ids", "post_states", "group_id", "trims", "source"}
_JSON_FIELDS = {"post_ids", "post_states", "trims"}
# A record with the record it replaced, found by the same SELECT, so the Output tab can show the old media ID.
_SELECT = "SELECT e.*, r.media_id AS replaced_media_id FROM production_exports e LEFT JOIN production_exports r ON r.id = e.replaces_id"
_FINISHED = ("uploaded", "queued")
# The folder a card works on; a card made without one works on its batch's input folder.
_SOURCE = "COALESCE(NULLIF(c.folder, ''), b.input_folder)"


class ExportRepository:
    """The records of tries to send a card's video to Postiz.

    A record belongs to a batch's folder, not only to a card: Run again replaces a batch's cards, and the
    record of what was already posted has to survive that.
    """

    def __init__(self, db: Database, now: Callable[[], str]) -> None:
        self._db = db
        self._now = now

    def start(self, card_id: int, sha256: str, caption: str, kind: str = "post", replaces_id: int | None = None) -> int:
        """A new record. A replace passes the record it replaces, so the chain of records stays linked."""
        stamp = self._now()
        cursor = self._db.execute(
            "INSERT INTO production_exports (card_id, batch_id, source_folder, batch_name, card_number, sha256, status, caption, kind, replaces_id, created_at, updated_at) "
            f"SELECT c.id, c.batch_id, {_SOURCE}, b.name, c.number, ?, 'uploading', ?, ?, ?, ?, ? "
            "FROM production_cards c JOIN production_batches b ON b.id = c.batch_id WHERE c.id = ?",
            (sha256, caption, kind, replaces_id, stamp, stamp, card_id),
        )
        if cursor.rowcount == 0:
            raise KeyError(card_id)
        return cursor.lastrowid  # type: ignore[return-value]

    def update(self, record_id: int, **fields) -> None:  # noqa: ANN003
        unknown = set(fields) - _FIELDS
        if unknown:
            raise ValueError(f"Cannot update {', '.join(sorted(unknown))}")
        assignments = ", ".join([*(f"{name} = ?" for name in fields), "updated_at = ?"])
        values = [json.dumps(value) if name in _JSON_FIELDS else value for name, value in fields.items()]
        self._db.execute(f"UPDATE production_exports SET {assignments} WHERE id = ?", (*values, self._now(), record_id))

    def delete(self, record_id: int) -> None:
        self._db.execute("DELETE FROM production_exports WHERE id = ?", (record_id,))

    def for_card(self, card_id: int, queued: bool = False) -> ExportRecord | None:
        """The newest record of this card, or of an earlier run's card of the same batch and folder, which Run again starts from.
        A record whose card was removed by Run again (its run was replaced) still matches; a card of the same run never does.

        queued: only the newest record that queued posts, the baseline a repost compares its cut against.
        """
        only_queued = " AND e.status = 'queued'" if queued else ""
        rows = self._db.query(
            f"{_SELECT} WHERE (e.card_id = ? OR ((e.batch_id, e.source_folder) = "
            f"(SELECT c.batch_id, {_SOURCE} FROM production_cards c JOIN production_batches b ON b.id = c.batch_id WHERE c.id = ?) "
            "AND (e.card_id IS NULL OR e.card_id IN (SELECT o.id FROM production_cards o WHERE o.run_id IS NOT (SELECT r.run_id FROM production_cards r WHERE r.id = ?))))"
            f"){only_queued} ORDER BY e.id DESC LIMIT 1",
            (card_id, card_id, card_id),
        )
        return _record(rows[0]) if rows else None

    def forget_card(self, card_id: int) -> None:
        """A deleted card's records go with it: the next card for its folder posts as new, and Postiz keeps what was sent."""
        self._db.execute("DELETE FROM production_exports WHERE card_id = ?", (card_id,))

    def count_all(self) -> int:
        return self._db.query("SELECT COUNT(*) AS n FROM production_exports")[0]["n"]

    def forget_all(self) -> int:
        """Every record goes: the next card of any folder posts as new. Postiz keeps what was sent."""
        count = self.count_all()
        self._db.execute("DELETE FROM production_exports")
        return count

    def forget_batch(self, batch_id: int) -> None:
        """A deleted batch's records go with it, for the same reason as a card's."""
        self._db.execute("DELETE FROM production_exports WHERE batch_id = ?", (batch_id,))

    def mark_checked(self, card_id: int) -> None:
        """The user looked in Postiz after an unclear try: the next try may go ahead."""
        record = self.for_card(card_id)
        if record is not None and record.status == "unclear":
            self.update(record.id, status="checked")

    def by_sha(self, sha256: str) -> ExportRecord | None:
        rows = self._db.query(f"{_SELECT} WHERE e.sha256 = ? AND e.status IN (?, ?) ORDER BY e.id DESC LIMIT 1", (sha256, *_FINISHED))
        return _record(rows[0]) if rows else None

    def list_all(self, limit: int = 200) -> list[ExportRecord]:
        return [_record(row) for row in self._db.query(f"{_SELECT} ORDER BY e.id DESC LIMIT ?", (limit,))]


def _record(row) -> ExportRecord:  # noqa: ANN001
    return ExportRecord(
        id=row["id"], card_id=row["card_id"], batch_id=row["batch_id"], source_folder=row["source_folder"], sha256=row["sha256"], status=row["status"],
        media_id=row["media_id"], queue_id=row["queue_id"], pipeline_id=row["pipeline_id"], folder=row["folder"], post_type=row["post_type"],
        caption=row["caption"], message=row["message"], created_at=row["created_at"], updated_at=row["updated_at"],
        batch_name=row["batch_name"], card_number=row["card_number"], kind=row["kind"],
        post_ids=[ExportPost(**post) for post in json.loads(row["post_ids"])], replaces_id=row["replaces_id"],
        replaced_media_id=row["replaced_media_id"], post_states=[ExportPostState(**state) for state in json.loads(row["post_states"])],
        group_id=row["group_id"],
        trims=json.loads(row["trims"]) if row["trims"] is not None else None, source=row["source"],
    )
