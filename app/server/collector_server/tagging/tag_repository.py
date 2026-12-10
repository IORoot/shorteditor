from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections.abc import Sequence

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database

# Tag names (primary names and aliases) are kept in one normal form: Unicode NFC (so a letter and its combining
# accent equal the single accented letter), lowercase, with each run of
# whitespace turned into one hyphen, after trimming ("Balance Beam" is stored as "balance-beam").
# A name is valid when it is made of letters and digits (any script) joined by single hyphens, with no
# hyphen at the start or end, and is at most MAX_NAME_LENGTH characters long.
MAX_NAME_LENGTH = 40
_VALID_NAME = re.compile(r"[^\W_]+(?:-[^\W_]+)*")
# Reserved for labels imported from Apple's classifier, so hand-made names cannot start with it.
APPLE_PREFIX = "apple-"


class InvalidTagName(ValueError):
    """The text cannot work as a tag name. The message is for the user."""


class TagNameClash(Exception):
    """The name is already used by a tag or an alias. The message is for the user."""


class TagNotFound(Exception):
    pass


class Tag(CamelModel):
    id: int
    name: str
    aliases: list[str]
    offered: bool


def normal_form(raw: str) -> str:
    return re.sub(r"\s+", "-", unicodedata.normalize("NFC", raw).strip().lower())


def hand_made_name(raw: str) -> str:
    """The stored form of a name the user typed. Raises InvalidTagName with a message for the user."""
    name = normal_form(raw)
    if name == "":
        raise InvalidTagName("Enter a name")
    if len(name) > MAX_NAME_LENGTH:
        raise InvalidTagName(f"A name can be at most {MAX_NAME_LENGTH} characters long")
    if not _VALID_NAME.fullmatch(name):
        raise InvalidTagName("A name can only have letters, numbers and single hyphens between them")
    if name.startswith(APPLE_PREFIX):
        raise InvalidTagName(f"Names starting with {APPLE_PREFIX} are kept for labels imported from Apple")
    return name


def apple_tag_name(label: str) -> str | None:
    """The tag name for a label from Apple's classifier: the prefix, then the label lowercase with each run of spaces and underscores
    turned into one hyphen ("sports_car" is "apple-sports-car"). None when the result would not be a valid name."""
    name = APPLE_PREFIX + normal_form(re.sub(r"[_\s]+", " ", label))
    return name if len(name) <= MAX_NAME_LENGTH and _VALID_NAME.fullmatch(name) else None


def is_valid_name(raw: str) -> bool:
    """Whether the text could be stored as a tag name (see hand_made_name)."""
    try:
        hand_made_name(raw)
    except InvalidTagName:
        return False
    return True


_TAGS_WITH_NAMES = """
SELECT t.id AS id, t.offered AS offered, n.name AS name, n.is_primary AS is_primary
FROM tags t JOIN tag_names n ON n.tag_id = t.id
"""


class TagRepository:
    """The controlled tag list, with each tag's aliases and the vocabulary version, kept in the app's database.

    Every name (primary or alias) is unique across the whole list; a unique index on the stored name holds that
    even when two requests race. The vocabulary version goes up by one for each change that could alter what the
    model is asked or how its answers are rewritten, and never for a change that leaves things as they were.
    """

    def __init__(self, db: Database) -> None:
        self._db = db
        with db.transaction() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS tags (id INTEGER PRIMARY KEY AUTOINCREMENT, offered INTEGER NOT NULL DEFAULT 1)")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS tag_names (name TEXT PRIMARY KEY, tag_id INTEGER NOT NULL REFERENCES tags(id), is_primary INTEGER NOT NULL)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS tag_names_by_tag ON tag_names (tag_id)")  # so deleting a tag finds its names without scanning them all
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS tag_primary_name ON tag_names (tag_id) WHERE is_primary = 1")
            conn.execute("CREATE TABLE IF NOT EXISTS vocabulary_version (id INTEGER PRIMARY KEY CHECK (id = 1), version INTEGER NOT NULL)")
            conn.execute("INSERT OR IGNORE INTO vocabulary_version (id, version) VALUES (1, 0)")

    def vocabulary_version(self) -> int:
        return int(self._db.query("SELECT version FROM vocabulary_version WHERE id = 1")[0]["version"])

    def list(self, search: str | None = None) -> list[Tag]:
        """Tags in name order. With search text, only tags whose name or any alias contains it (as typed or in normal form)."""
        return _tags_from(self._db.query(*_list_query(search)))

    def list_with_version(self, search: str | None = None) -> tuple[list[Tag], int]:
        """The same list and the vocabulary version, read together so the version belongs to exactly that list."""
        with self._db.transaction() as conn:
            tags = _tags_from(conn.execute(*_list_query(search)).fetchall())
            version = int(conn.execute("SELECT version FROM vocabulary_version WHERE id = 1").fetchone()["version"])
        return tags, version
    def get(self, tag_id: int) -> Tag | None:
        return next(iter(_tags_from(self._db.query(_TAGS_WITH_NAMES + " WHERE t.id = ?", (tag_id,)))), None)

    def create(self, raw_name: str, *, offered: bool = True) -> Tag:
        with self._db.transaction() as conn:
            tag_id = self.create_within(conn, raw_name, offered=offered)
        return self._existing(tag_id)

    def create_within(self, conn: sqlite3.Connection, raw_name: str, *, offered: bool = True) -> int:
        """Make the tag in the transaction the caller holds open on this database, and return its id. Raises InvalidTagName or
        TagNameClash; the caller's transaction then rolls back."""
        name = hand_made_name(raw_name)
        try:
            tag_id = int(conn.execute("INSERT INTO tags (offered) VALUES (?)", (int(offered),)).lastrowid)
            conn.execute("INSERT INTO tag_names (name, tag_id, is_primary) VALUES (?, ?, 1)", (name, tag_id))
        except sqlite3.IntegrityError as error:
            raise self._clash(name) from error
        bump_version(conn)
        return tag_id

    def import_apple(self, names: Sequence[str]) -> dict[str, int]:
        """The id of the tag for each of these names (see apple_tag_name), making each one that is not in the list yet, not offered to the AI model.
        The vocabulary version does not change: it counts changes to what the model is offered or how its answers are read, and neither is affected."""
        ids: dict[str, int] = {}
        with self._db.transaction() as conn:
            for name in names:
                if not name.startswith(APPLE_PREFIX):
                    raise InvalidTagName(f"Imported names start with {APPLE_PREFIX}")
                row = conn.execute("SELECT tag_id FROM tag_names WHERE name = ?", (name,)).fetchone()
                if row is None:
                    tag_id = int(conn.execute("INSERT INTO tags (offered) VALUES (0)").lastrowid)
                    conn.execute("INSERT INTO tag_names (name, tag_id, is_primary) VALUES (?, ?, 1)", (name, tag_id))
                else:
                    tag_id = int(row["tag_id"])
                ids[name] = tag_id
        return ids

    def update(self, tag_id: int, *, name: str | None = None, offered: bool | None = None) -> Tag:
        """Rename the tag and or change its offered flag. Values that match what is stored change nothing."""
        new_name = hand_made_name(name) if name is not None else None
        try:
            with self._db.transaction() as conn:
                row = conn.execute("SELECT offered FROM tags WHERE id = ?", (tag_id,)).fetchone()
                if row is None:
                    raise TagNotFound(tag_id)
                changed = False
                if offered is not None and bool(row["offered"]) != offered:
                    conn.execute("UPDATE tags SET offered = ? WHERE id = ?", (int(offered), tag_id))
                    changed = True
                if new_name is not None and new_name != _primary_name(conn, tag_id):
                    conn.execute("UPDATE tag_names SET name = ? WHERE tag_id = ? AND is_primary = 1", (new_name, tag_id))
                    changed = True
                if changed:
                    bump_version(conn)
        except sqlite3.IntegrityError as error:
            raise self._clash(new_name or "") from error
        return self._existing(tag_id)

    def add_alias(self, tag_id: int, raw_alias: str) -> Tag:
        with self._db.transaction() as conn:
            self.add_alias_within(conn, tag_id, raw_alias)
        return self._existing(tag_id)

    def add_alias_within(self, conn: sqlite3.Connection, tag_id: int, raw_alias: str) -> None:
        """Add the alias in the transaction the caller holds open on this database. Raises InvalidTagName, TagNotFound or
        TagNameClash; the caller's transaction then rolls back."""
        alias = hand_made_name(raw_alias)
        if conn.execute("SELECT 1 FROM tags WHERE id = ?", (tag_id,)).fetchone() is None:
            raise TagNotFound(tag_id)
        try:
            conn.execute("INSERT INTO tag_names (name, tag_id, is_primary) VALUES (?, ?, 0)", (alias, tag_id))
        except sqlite3.IntegrityError as error:
            raise self._clash(alias) from error
        bump_version(conn)

    def remove_alias(self, tag_id: int, raw_alias: str) -> Tag:
        alias = normal_form(raw_alias)
        with self._db.transaction() as conn:
            if conn.execute("SELECT 1 FROM tags WHERE id = ?", (tag_id,)).fetchone() is None:
                raise TagNotFound(tag_id)
            removed = conn.execute("DELETE FROM tag_names WHERE name = ? AND tag_id = ? AND is_primary = 0", (alias, tag_id)).rowcount
            if removed:
                bump_version(conn)
        return self._existing(tag_id)

    def _existing(self, tag_id: int) -> Tag:
        tag = self.get(tag_id)
        if tag is None:
            raise TagNotFound(tag_id)
        return tag

    def _clash(self, name: str) -> TagNameClash:
        """The error for a name that is already taken, saying what holds it."""
        rows = self._db.query(
            "SELECT n.is_primary AS is_primary, p.name AS owner FROM tag_names n JOIN tag_names p ON p.tag_id = n.tag_id AND p.is_primary = 1 WHERE n.name = ?",
            (name,),
        )
        if rows and rows[0]["is_primary"]:
            return TagNameClash(f"{name} is already a tag")
        if rows:
            return TagNameClash(f"{name} is already an alias of {rows[0]['owner']}")
        return TagNameClash(f"{name} is already in use")


def _list_query(search: str | None) -> tuple[str, tuple[str, ...]]:
    wanted = unicodedata.normalize("NFC", search or "").strip().lower()
    if not wanted:
        return _TAGS_WITH_NAMES, ()
    sql = _TAGS_WITH_NAMES + " WHERE t.id IN (SELECT tag_id FROM tag_names WHERE instr(name, ?) > 0 OR instr(name, ?) > 0)"
    return sql, (wanted, normal_form(wanted))


def _primary_name(conn: sqlite3.Connection, tag_id: int) -> str:
    return str(conn.execute("SELECT name FROM tag_names WHERE tag_id = ? AND is_primary = 1", (tag_id,)).fetchone()["name"])


def bump_version(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE vocabulary_version SET version = version + 1 WHERE id = 1")


def _tags_from(rows: list[sqlite3.Row]) -> list[Tag]:
    primary: dict[int, str] = {}
    offered: dict[int, bool] = {}
    aliases: dict[int, list[str]] = {}
    for row in rows:
        offered[row["id"]] = bool(row["offered"])
        aliases.setdefault(row["id"], [])
        if row["is_primary"]:
            primary[row["id"]] = row["name"]
        else:
            aliases[row["id"]].append(row["name"])
    tags = [Tag(id=tag_id, name=primary[tag_id], aliases=sorted(aliases[tag_id]), offered=offered[tag_id]) for tag_id in primary]
    return sorted(tags, key=lambda tag: tag.name)
