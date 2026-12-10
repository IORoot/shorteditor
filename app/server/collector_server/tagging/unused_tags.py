from __future__ import annotations

from collections.abc import Sequence

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database

from .file_repository import FileRepository
from .tag_repository import APPLE_PREFIX, TagRepository, bump_version

MAX_LISTED = 500  # the most tags a list names; `total` is always the real number
MAX_NAMES_REPORTED = 50  # the most names a deletion reports back

# A tag is unused when no file holds it (applied or queued for review, missing files included) and no waiting proposal suggests rewriting to it.
# NOT IN over a subquery lets SQLite build one lookup of the used ids instead of scanning the file tags once per tag.
_UNUSED = (
    "t.id NOT IN (SELECT tag_id FROM tagging_file_tags) "
    "AND t.id NOT IN (SELECT suggested_tag_id FROM tagging_proposals WHERE suggested_tag_id IS NOT NULL)"
)


class UnusedTag(CamelModel):
    id: int
    name: str
    aliases: list[str]
    file_count: int  # always 0: a tag with a file is not unused. Sent so the list can show the count the user is told about
    imported: bool  # imported from Apple's classifier
    offered: bool  # offered to the AI model: deleting it changes the vocabulary version, so files tagged by the model show as out of date


class UnusedTagList(CamelModel):
    tags: list[UnusedTag]  # in name order, at most MAX_LISTED
    total: int
    truncated: bool


class UnusedTagsRemoved(CamelModel):
    removed: int
    names: list[str]  # the first MAX_NAMES_REPORTED, in name order
    skipped: int  # asked for by id but not deleted: it became used in the meantime, or is no longer in the list


class UnusedTags:
    """Finding and deleting the tags no file uses. Only the tags (with their aliases) go: files, their other tags, stamps and proposals are never changed."""

    def __init__(self, db: Database) -> None:
        self._db = db
        TagRepository(db)  # make the tables read below
        FileRepository(db)

    def list(self) -> UnusedTagList:
        with self._db.transaction() as conn:
            rows = conn.execute(
                f"SELECT t.id AS id, t.offered AS offered, p.name AS name FROM tags t JOIN tag_names p ON p.tag_id = t.id AND p.is_primary = 1 WHERE {_UNUSED} ORDER BY p.name LIMIT ?",
                (MAX_LISTED,),
            ).fetchall()
            total = int(conn.execute(f"SELECT COUNT(*) AS n FROM tags t WHERE {_UNUSED}").fetchone()["n"])
            aliases: dict[int, list[str]] = {row["id"]: [] for row in rows}
            for alias in conn.execute(f"SELECT n.tag_id AS id, n.name AS name FROM tag_names n JOIN tags t ON t.id = n.tag_id WHERE n.is_primary = 0 AND {_UNUSED} ORDER BY n.name"):
                if alias["id"] in aliases:
                    aliases[alias["id"]].append(alias["name"])
        tags = [UnusedTag(id=row["id"], name=row["name"], aliases=aliases[row["id"]], file_count=0, imported=row["name"].startswith(APPLE_PREFIX), offered=bool(row["offered"])) for row in rows]
        return UnusedTagList(tags=tags, total=total, truncated=total > len(tags))

    def delete(self, ids: Sequence[int] | None = None) -> UnusedTagsRemoved:
        """Delete the tags that are unused now, in one transaction (only those among `ids` when given; a listed tag that has since been used is skipped).
        The vocabulary version goes up once if any deleted tag was offered to the AI model: that changes what the model is asked."""
        with self._db.transaction() as conn:
            found = conn.execute(
                f"SELECT t.id AS id, t.offered AS offered, p.name AS name FROM tags t JOIN tag_names p ON p.tag_id = t.id AND p.is_primary = 1 WHERE {_UNUSED} ORDER BY p.name"
            ).fetchall()
            wanted = None if ids is None else set(ids)
            doomed = [row for row in found if wanted is None or row["id"] in wanted]
            conn.executemany("DELETE FROM tag_names WHERE tag_id = ?", [(row["id"],) for row in doomed])
            conn.executemany("DELETE FROM tags WHERE id = ?", [(row["id"],) for row in doomed])
            if any(row["offered"] for row in doomed):
                bump_version(conn)
        return UnusedTagsRemoved(
            removed=len(doomed), names=[row["name"] for row in doomed[:MAX_NAMES_REPORTED]], skipped=0 if wanted is None else len(wanted) - len(doomed)
        )

