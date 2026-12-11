from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal, NamedTuple

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database

from .file_cursor import DEFAULT_SORT, Cursor, SortKey, encode_cursor
from .media_files import MediaKind
from .proposal_store import FileProposal, create_proposal_tables, replace_file_proposals
from .stamps import CURRENT, CurrentStamps, Staleness, TaggingStamp, settings_text, staleness

FileStatus = Literal["pending", "tagged"]  # whether a file is missing is a separate flag, so a missing file keeps its status
PENDING: FileStatus = "pending"
TAGGED: FileStatus = "tagged"

# The status filter: the stored statuses, plus the two states that the stored status and the missing flag do not give on their own.
StatusFilter = Literal["pending", "tagged", "outOfDate", "missing"]
FILE_FILTERS: tuple[StatusFilter, ...] = ("pending", "tagged", "outOfDate", "missing")


# A tag stored against a file is either applied, or queued for the user to approve or reject.
TagState = Literal["applied", "review"]
APPLIED: TagState = "applied"
REVIEW: TagState = "review"
# The tag filter's choice of state: any state, or one of the two.
TagFilter = Literal["any", "applied", "review"]
TAG_FILTERS: tuple[TagFilter, ...] = ("any", APPLIED, REVIEW)


_NO_STAMPS: CurrentStamps = {}


class FileAlreadyRegistered(Exception):
    pass


class TaggedFile(CamelModel):
    id: int
    fingerprint: str
    path: str
    folder_id: int
    size: int
    kind: MediaKind
    first_seen_at: str
    status: FileStatus
    missing: bool  # the file could not be found where it was; it keeps its status and its tags


class RegisteredPath(NamedTuple):
    id: int
    path: str


class FileTag(CamelModel):
    name: str
    confidence: float


class FileListing(CamelModel):
    id: int
    name: str
    path: str
    folder_id: int
    folder_path: str | None  # None when the folder has since been removed from the list
    kind: MediaKind
    status: FileStatus
    missing: bool
    tags: list[FileTag]  # the applied tags
    review_tags: list[FileTag]  # the queued tags, waiting for the user
    waiting_for_review: bool  # whether any tag is queued, or any proposed tag is waiting
    stamp: TaggingStamp | None
    stale: bool  # tagged, not missing, and its stamp differs from the one it would get now
    stale_reason: str | None  # why, in plain words, when stale


class FilePage(CamelModel):
    files: list[FileListing]
    has_more: bool
    next_cursor: str | None  # give it back as `cursor` for the next page; None when there is no next page


@dataclass(frozen=True)
class FileQuery:
    """What the file list asks for. Every filter is optional and they combine. Sorted by `sort` (the file's id by default, newest first),
    ties broken by the file id in the same direction. `after` continues from a cursor; `before` is the older list's file id ceiling and is
    only for the default order."""

    folder_id: int | None = None
    subtree: bool = False  # with a folder: also the files in its subfolders, by path
    status: StatusFilter | None = None
    kind: MediaKind | None = None
    tag_id: int | None = None
    tag_state: TagFilter = "any"  # which state of the tag to match, when a tag is given
    missing: bool | None = None  # only the missing files (True) or only the others (False)
    stale: bool | None = None  # only the out of date files (True) or only the others (False)
    sort: SortKey = DEFAULT_SORT
    descending: bool = True
    after: Cursor | None = None
    before: int | None = None
    limit: int = 200


class FileRepository:
    """The files registered from Tagging folders, each identified by its fingerprint."""

    def __init__(self, db: Database) -> None:
        self._db = db
        db.execute(
            "CREATE TABLE IF NOT EXISTS tagging_files ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL UNIQUE, path TEXT NOT NULL, folder_id INTEGER NOT NULL, "
            "size INTEGER NOT NULL, kind TEXT NOT NULL, first_seen_at TEXT NOT NULL, status TEXT NOT NULL, missing INTEGER NOT NULL DEFAULT 0)"
        )
        # A table made before files could be marked missing has no missing column; none of its files were missing.
        if "missing" not in {row["name"] for row in db.query("PRAGMA table_info(tagging_files)")}:
            db.execute("ALTER TABLE tagging_files ADD COLUMN missing INTEGER NOT NULL DEFAULT 0")
        db.execute("CREATE INDEX IF NOT EXISTS tagging_files_by_missing ON tagging_files (missing, folder_id)")
        # tag_id points at the tags table, which TagRepository creates, so it is not declared as a foreign key here.
        db.execute(
            "CREATE TABLE IF NOT EXISTS tagging_file_tags ("
            "file_id INTEGER NOT NULL REFERENCES tagging_files(id), tag_id INTEGER NOT NULL, confidence REAL NOT NULL, "
            "state TEXT NOT NULL DEFAULT 'applied', decided INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (file_id, tag_id))"
        )
        # A table made before tags could be queued has no state column; its rows were all applied.
        if "state" not in {row["name"] for row in db.query("PRAGMA table_info(tagging_file_tags)")}:
            db.execute(f"ALTER TABLE tagging_file_tags ADD COLUMN state TEXT NOT NULL DEFAULT '{APPLIED}'")
        # A table made before decisions were recorded has no decided column; its rows were never decided.
        if "decided" not in {row["name"] for row in db.query("PRAGMA table_info(tagging_file_tags)")}:
            db.execute("ALTER TABLE tagging_file_tags ADD COLUMN decided INTEGER NOT NULL DEFAULT 0")
        # A queued tag the user rejected for this file, so that a re-tag does not queue it again.
        db.execute("CREATE TABLE IF NOT EXISTS tagging_file_rejections (file_id INTEGER NOT NULL, tag_id INTEGER NOT NULL, PRIMARY KEY (file_id, tag_id))")
        db.execute(
            "CREATE TABLE IF NOT EXISTS tagging_stamps ("
            "file_id INTEGER PRIMARY KEY REFERENCES tagging_files(id), engine TEXT NOT NULL, model TEXT NOT NULL, "
            "vocabulary_version INTEGER NOT NULL, input_settings TEXT NOT NULL, tagged_at TEXT NOT NULL)"
        )
        create_proposal_tables(db)

    def get(self, file_id: int) -> TaggedFile | None:
        rows = self._db.query("SELECT * FROM tagging_files WHERE id = ?", (file_id,))
        return _file(rows[0]) if rows else None

    def listing(self, file_id: int, current: CurrentStamps = _NO_STAMPS) -> FileListing | None:
        """The file with its tags and stamp. `current` is the stamps files would get now: without it no file is called out of date."""
        rows = self._db.query(_LISTING_SQL + " WHERE f.id = ?", (file_id,))
        return self._listings(rows, current)[0] if rows else None

    def page(self, query: FileQuery, *, current: CurrentStamps = _NO_STAMPS) -> FilePage:
        """One page of the files that match the query, in its order, at most query.limit of them. The page is read with one query: the sort key is
        worked out once for each matching file in SQL, the rows after the cursor are kept, and only limit + 1 rows come back, the extra one saying
        whether there is a next page. `current` is the stamps files would get now: without it no file is called out of date."""
        conditions, params = self._conditions(query, current)
        key_sql, key_params = _sort_key(query.sort, current)
        outer, outer_params = [], []
        if query.after is not None:
            beyond = "<" if query.descending else ">"  # the rows after the cursor in this order; ties go by file id in the same direction
            outer.append(f"(t.sort_key {beyond} ? OR (t.sort_key = ? AND t.id {beyond} ?))")
            outer_params += [query.after.key, query.after.key, query.after.file_id]
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        direction = "DESC" if query.descending else "ASC"
        outer_where = f" WHERE {' AND '.join(outer)}" if outer else ""
        rows = self._db.query(
            f"SELECT * FROM (SELECT {_LISTED_COLUMNS}, {key_sql} AS sort_key {_LISTING_FROM}{where}) AS t{outer_where} "
            f"ORDER BY t.sort_key {direction}, t.id {direction} LIMIT ?",
            (*key_params, *params, *outer_params, query.limit + 1),
        )
        shown = rows[: query.limit]
        has_more = len(rows) > query.limit
        next_cursor = None
        if has_more:
            last = shown[-1]
            next_cursor = encode_cursor(Cursor(sort=query.sort, descending=query.descending, key=last["sort_key"], file_id=last["id"]))
        return FilePage(files=self._listings(shown, current), has_more=has_more, next_cursor=next_cursor)

    def _conditions(self, query: FileQuery, current: CurrentStamps) -> tuple[list[str], list[object]]:
        """The WHERE conditions of a file query, on files `f` and their stamps `s`, with their parameters."""
        conditions: list[str] = []
        params: list[object] = []

        def add(sql: str, *values: object) -> None:
            conditions.append(sql)
            params.extend(values)

        if query.folder_id is not None:
            folder = self._db.query("SELECT path FROM tagging_folders WHERE id = ?", (query.folder_id,)) if query.subtree else []
            if folder:
                # The folder's own path plus a separator, so /a/b takes /a/b/... and never /a/bc/...
                prefix = folder[0]["path"].rstrip("/") + "/"
                add("(f.folder_id = ? OR substr(f.path, 1, ?) = ?)", query.folder_id, len(prefix), prefix)
            else:
                add("f.folder_id = ?", query.folder_id)
        if query.status in (PENDING, TAGGED):
            add("f.status = ?", query.status)
        elif query.status == "outOfDate":
            stale_sql, stale_params = stale_condition(current)
            conditions.append(stale_sql)
            params.extend(stale_params)
        elif query.status == "missing":
            add("f.missing = 1")
        if query.kind is not None:
            add("f.kind = ?", query.kind)
        if query.tag_id is not None:
            if query.tag_state == "any":
                add("EXISTS (SELECT 1 FROM tagging_file_tags ft WHERE ft.file_id = f.id AND ft.tag_id = ?)", query.tag_id)
            else:
                add("EXISTS (SELECT 1 FROM tagging_file_tags ft WHERE ft.file_id = f.id AND ft.tag_id = ? AND ft.state = ?)", query.tag_id, query.tag_state)
        if query.missing is not None:
            add("f.missing = ?", int(query.missing))
        if query.stale is not None:
            stale_sql, stale_params = stale_condition(current)
            conditions.append(stale_sql if query.stale else f"NOT {stale_sql}")
            params.extend(stale_params)
        if query.before is not None:
            add("f.id < ?", query.before)
        return conditions, params

    def replace_tags(
        self, file_id: int, *, applied: list[tuple[int, float]], queued: list[tuple[int, float]], stamp: TaggingStamp,
        proposals: Sequence[FileProposal] = (),
    ) -> None:
        """Make these the file's applied and queued tags (tag id and confidence), its proposed tags and its stamp, dropping any it had before,
        and mark it tagged, all in one transaction. Tags the user decided on (approved, or applied by approving a proposal) are kept as they are,
        and a queued tag the user rejected for this file is left out.

        A tag deleted since the caller read the tag list (see UnusedTags) is left out, and so is a proposal's suggestion of it. The check and the
        writes share one transaction, which holds the database lock, so a deletion cannot commit in between."""
        with self._db.transaction() as conn:
            wanted = {tag_id for tag_id, _ in (*applied, *queued)} | {p.suggested_tag_id for p in proposals if p.suggested_tag_id is not None}
            found = {row["id"] for row in conn.execute(f"SELECT id FROM tags WHERE id IN ({','.join('?' * len(wanted))})", tuple(wanted)).fetchall()} if wanted else set()
            kept = {row["tag_id"] for row in conn.execute("SELECT tag_id FROM tagging_file_tags WHERE file_id = ? AND decided = 1", (file_id,)).fetchall()}
            rejected = {row["tag_id"] for row in conn.execute("SELECT tag_id FROM tagging_file_rejections WHERE file_id = ?", (file_id,)).fetchall()}
            conn.execute("DELETE FROM tagging_file_tags WHERE file_id = ? AND decided = 0", (file_id,))
            conn.executemany(
                "INSERT INTO tagging_file_tags (file_id, tag_id, confidence, state) VALUES (?, ?, ?, ?)",
                [
                    (file_id, tag_id, confidence, state)
                    for state, tags in ((APPLIED, applied), (REVIEW, queued))
                    for tag_id, confidence in tags
                    if tag_id in found and tag_id not in rejected and tag_id not in kept
                ],
            )
            proposals = [p if p.suggested_tag_id is None or p.suggested_tag_id in found else replace(p, suggested_tag_id=None) for p in proposals]
            conn.execute(
                "INSERT OR REPLACE INTO tagging_stamps (file_id, engine, model, vocabulary_version, input_settings, tagged_at) VALUES (?, ?, ?, ?, ?, ?)",
                (file_id, stamp.engine, stamp.model, stamp.vocabulary_version, settings_text(stamp.input_settings), stamp.tagged_at),
            )
            replace_file_proposals(conn, file_id, proposals)
            conn.execute("UPDATE tagging_files SET status = ? WHERE id = ?", (TAGGED, file_id))

    def _listings(self, rows: list[sqlite3.Row], current: CurrentStamps) -> list[FileListing]:
        ids = [row["id"] for row in rows]
        marks = ",".join("?" * len(ids))
        tags: dict[tuple[int, str], list[FileTag]] = {}
        stamps: dict[int, TaggingStamp] = {}
        proposing: set[int] = set()  # files with a proposed tag waiting
        if ids:
            proposing = {row["file_id"] for row in self._db.query(f"SELECT DISTINCT file_id FROM tagging_proposals WHERE file_id IN ({marks})", ids)}
            for row in self._db.query(
                "SELECT ft.file_id AS file_id, ft.state AS state, n.name AS name, ft.confidence AS confidence FROM tagging_file_tags ft "
                f"JOIN tag_names n ON n.tag_id = ft.tag_id AND n.is_primary = 1 WHERE ft.file_id IN ({marks}) ORDER BY ft.confidence DESC, n.name",
                ids,
            ):
                tags.setdefault((row["file_id"], row["state"]), []).append(FileTag(name=row["name"], confidence=row["confidence"]))
            for row in self._db.query(f"SELECT * FROM tagging_stamps WHERE file_id IN ({marks})", ids):
                stamps[row["file_id"]] = TaggingStamp(
                    engine=row["engine"], model=row["model"], vocabulary_version=row["vocabulary_version"],
                    input_settings=json.loads(row["input_settings"]), tagged_at=row["tagged_at"],
                )
        def out_of_date(row: sqlite3.Row) -> Staleness:
            if row["status"] != TAGGED or row["missing"]:
                return CURRENT
            return staleness(row["kind"], stamps.get(row["id"]), current)

        return [
            FileListing(
                id=row["id"], name=os.path.basename(row["path"]), path=row["path"], folder_id=row["folder_id"], folder_path=row["folder_path"],
                kind=row["kind"], status=row["status"], missing=bool(row["missing"]), tags=tags.get((row["id"], APPLIED), []), review_tags=tags.get((row["id"], REVIEW), []),
                waiting_for_review=(row["id"], REVIEW) in tags or row["id"] in proposing, stamp=stamps.get(row["id"]),
                stale=checked.stale, stale_reason=checked.reason,
            )
            for row, checked in ((row, out_of_date(row)) for row in rows)
        ]

    def find(self, fingerprint: str) -> TaggedFile | None:
        rows = self._db.query("SELECT * FROM tagging_files WHERE fingerprint = ?", (fingerprint,))
        return _file(rows[0]) if rows else None

    def add(self, *, fingerprint: str, path: str, folder_id: int, size: int, kind: MediaKind, first_seen_at: str) -> TaggedFile:
        try:
            cursor = self._db.execute(
                "INSERT INTO tagging_files (fingerprint, path, folder_id, size, kind, first_seen_at, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (fingerprint, path, folder_id, size, kind, first_seen_at, PENDING),
            )
        except sqlite3.IntegrityError as error:
            raise FileAlreadyRegistered(fingerprint) from error
        return TaggedFile(id=int(cursor.lastrowid), fingerprint=fingerprint, path=path, folder_id=folder_id, size=size, kind=kind, first_seen_at=first_seen_at, status=PENDING, missing=False)

    def move(self, file_id: int, *, path: str, folder_id: int) -> None:
        """The file is now at this path, so it is not missing."""
        self._db.execute("UPDATE tagging_files SET path = ?, folder_id = ?, missing = 0 WHERE id = ?", (path, folder_id, file_id))

    def pending_counts(self) -> dict[int, int]:
        """Files waiting to be tagged in each folder. A missing file cannot be tagged, so it is not counted."""
        rows = self._db.query("SELECT folder_id, COUNT(*) AS n FROM tagging_files WHERE status = ? AND missing = 0 GROUP BY folder_id", (PENDING,))
        return {row["folder_id"]: row["n"] for row in rows}

    def stale_counts(self, current: CurrentStamps) -> dict[int, int]:
        """Tagged files out of date against `current` in each folder. A missing file is not counted."""
        stale_sql, params = stale_condition(current)
        rows = self._db.query(f"SELECT f.folder_id AS folder_id, COUNT(*) AS n {_FROM_FILES_AND_STAMPS} WHERE {stale_sql} GROUP BY f.folder_id", params)
        return {row["folder_id"]: row["n"] for row in rows}

    def missing_counts(self) -> dict[int, int]:
        rows = self._db.query("SELECT folder_id, COUNT(*) AS n FROM tagging_files WHERE missing = 1 GROUP BY folder_id")
        return {row["folder_id"]: row["n"] for row in rows}

    def missing_count(self) -> int:
        """How many files are marked missing, in every folder, including folders no longer on the list."""
        return self._db.query("SELECT COUNT(*) AS n FROM tagging_files WHERE missing = 1")[0]["n"]

    def registered_in(self, folder_id: int) -> list[RegisteredPath]:
        """The id and path of each file of the folder that is not already marked missing."""
        return [RegisteredPath(row["id"], row["path"]) for row in self._db.query("SELECT id, path FROM tagging_files WHERE folder_id = ? AND missing = 0", (folder_id,))]

    def mark_missing(self, file_ids: Sequence[int]) -> int:
        """Mark these files missing, in one statement. Nothing else about them changes. Returns how many were not missing before."""
        return self._set_missing(file_ids, missing=True)

    def mark_found(self, file_ids: Sequence[int]) -> int:
        """Clear the missing mark of these files, in one statement. Returns how many were missing before."""
        return self._set_missing(file_ids, missing=False)

    def mark_folder_missing(self, folder_id: int) -> int:
        """Mark every file of the folder missing. Returns how many were not missing before."""
        return self._db.execute("UPDATE tagging_files SET missing = 1 WHERE folder_id = ? AND missing = 0", (folder_id,)).rowcount

    def _set_missing(self, file_ids: Sequence[int], *, missing: bool) -> int:
        if not file_ids:
            return 0
        # The ids go in as one JSON list, so any number of them is one statement.
        return self._db.execute(
            "UPDATE tagging_files SET missing = ? WHERE missing = ? AND id IN (SELECT value FROM json_each(?))", (int(missing), int(not missing), json.dumps(list(file_ids)))
        ).rowcount


_FROM_FILES_AND_STAMPS = "FROM tagging_files f LEFT JOIN tagging_stamps s ON s.file_id = f.id"


def stale_condition(current: CurrentStamps) -> tuple[str, list[object]]:
    """The one rule for a file being out of date, as SQL on files `f` left joined to their stamps `s` (see _FROM_FILES_AND_STAMPS): tagged, not missing,
    and its stored stamp is not the one a file of its kind would get now. Stamps are compared as stored columns, the input settings as their canonical text.
    Returns the condition (in brackets) and its parameters. A kind with no stamp now is never out of date, and with no kind at all the condition is never true."""
    parts: list[str] = []
    params: list[object] = [TAGGED]
    for kind, key in current.items():
        same = "s.file_id IS NOT NULL AND s.engine = ? AND s.model = ? AND s.input_settings = ?"
        same_params: list[object] = [key.engine, key.model, key.settings]
        if key.vocabulary_version is not None:
            same += " AND s.vocabulary_version = ?"
            same_params.append(key.vocabulary_version)
        parts.append(f"(f.kind = ? AND NOT ({same}))")
        params.extend([kind, *same_params])
    if not parts:
        return "(0)", []
    return f"(f.status = ? AND f.missing = 0 AND ({' OR '.join(parts)}))", params


_LISTED_COLUMNS = "f.id AS id, f.path AS path, f.folder_id AS folder_id, d.path AS folder_path, f.kind AS kind, f.status AS status, f.missing AS missing"
_LISTING_FROM = "FROM tagging_files f LEFT JOIN tagging_folders d ON d.id = f.folder_id LEFT JOIN tagging_stamps s ON s.file_id = f.id"
_LISTING_SQL = f"SELECT {_LISTED_COLUMNS} {_LISTING_FROM}"


def _sort_key(sort: SortKey, current: CurrentStamps) -> tuple[str, list[object]]:
    """The SQL for a file's sort key on files `f` (and stamps `s`), with its parameters. Name is the file name, lower case (the part of the path after
    the last slash, found without a function that splits strings). Status ranks a missing file 3, an out of date file 2, a tagged file 1 and a
    pending file 0, the same states the status filter gives. Tag count is the applied tags."""
    if sort == "name":
        return "lower(replace(f.path, rtrim(f.path, replace(f.path, '/', '')), ''))", []
    if sort == "size":
        return "f.size", []
    if sort == "tagCount":
        return "(SELECT COUNT(*) FROM tagging_file_tags ft WHERE ft.file_id = f.id AND ft.state = ?)", [APPLIED]
    if sort == "status":
        stale_sql, stale_params = stale_condition(current)
        return f"(CASE WHEN f.missing = 1 THEN 3 WHEN {stale_sql} THEN 2 WHEN f.status = ? THEN 1 ELSE 0 END)", [*stale_params, TAGGED]
    return "f.id", []  # dateAdded: the id is handed out in the order files are added


def _file(row) -> TaggedFile:
    return TaggedFile(
        id=row["id"], fingerprint=row["fingerprint"], path=row["path"], folder_id=row["folder_id"], size=row["size"],
        kind=row["kind"], first_seen_at=row["first_seen_at"], status=row["status"], missing=bool(row["missing"]),
    )
