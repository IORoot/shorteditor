from __future__ import annotations

import os
import sqlite3
from collections import Counter
from dataclasses import dataclass

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database

from .file_repository import APPLIED
from .proposal_store import create_proposal_tables
from .proxy_cache import ProxyCache
from .tag_repository import TagRepository, is_valid_name, normal_form

EXAMPLES = 3  # file names shown with a proposal


class ProposalNotFound(Exception):
    """No file has that proposed tag waiting: it was already approved or rejected, or never proposed."""


class BadProposalCursor(ValueError):
    """The `before` cursor is not one this queue handed out."""


@dataclass(frozen=True)
class RewriteTo:
    """Approve as another wording of this existing tag."""

    tag_id: int


@dataclass(frozen=True)
class AddAsNewTag:
    """Approve as a tag of its own."""


@dataclass(frozen=True)
class UseSuggestion:
    """Approve as the model's (most often) suggested rewrite, or as a new tag when it suggested none."""


ApprovalChoice = RewriteTo | AddAsNewTag | UseSuggestion


class ProposalItem(CamelModel):
    name: str
    suggested_primary_id: int | None
    suggested_primary_name: str | None
    file_count: int
    confidence: float  # the highest of its files
    examples: list[str]  # up to EXAMPLES file names, the most confident files first


class ProposalPage(CamelModel):
    items: list[ProposalItem]
    total: int
    has_more: bool


def cursor_of(item: ProposalItem) -> str:
    """The place after this proposal: its name, which does not change as files are tagged, unlike its file count."""
    return item.name


def _parse_cursor(before: str) -> str:
    if normal_form(before) != before or not is_valid_name(before):
        raise BadProposalCursor(before)
    return before


def _most_frequent(counts: Counter[int]) -> int | None:
    """The suggested tag id most files gave; the lowest id when several tie."""
    return min(counts, key=lambda tag_id: (-counts[tag_id], tag_id)) if counts else None


# How many files suggested each existing tag for a proposal. A suggestion whose tag is gone does not count.
_SUGGESTIONS = (
    "SELECT p.name AS name, p.suggested_tag_id AS tag_id, COUNT(*) AS n FROM tagging_proposals p "
    "JOIN tag_names n ON n.tag_id = p.suggested_tag_id AND n.is_primary = 1 WHERE p.name IN ({marks}) GROUP BY p.name, p.suggested_tag_id"
)


class ProposalQueue:
    """Proposed tags waiting for the user. Files that proposed the same wording share one proposal.

    Approving makes the wording another name of a tag (the alias) or a tag of its own, and applies that tag to every
    file that proposed it. Rejecting remembers the wording so it is not proposed again. Each is one transaction."""

    def __init__(self, db: Database, tags: TagRepository, *, proxies: ProxyCache | None = None) -> None:
        self._db, self._tags = db, tags
        self._proxies = proxies  # told which files a decision may have left with nothing waiting, to remove their proxies
        create_proposal_tables(db)

    def rejected_names(self) -> set[str]:
        return {row["name"] for row in self._db.query("SELECT name FROM rejected_proposals")}

    def total(self) -> int:
        return int(self._db.query("SELECT COUNT(DISTINCT name) AS n FROM tagging_proposals")[0]["n"])

    def page(self, *, before: str | None = None, limit: int = 50) -> ProposalPage:
        """Proposals by name, at most limit of them, after the place `before` when given. Name order, not file count,
        so that tagging files between two pages never makes a proposal be skipped or shown twice."""
        having, params = "", []
        if before is not None:
            having, params = "HAVING name > ?", [_parse_cursor(before)]
        rows = self._db.query(
            f"SELECT name, COUNT(*) AS files, MAX(confidence) AS confidence FROM tagging_proposals GROUP BY name {having} ORDER BY name LIMIT ?",
            (*params, limit + 1),
        )
        names = [row["name"] for row in rows[:limit]]
        suggestions = self._suggestions(names)
        items = []
        for row in rows[:limit]:
            tag_id = suggestions.get(row["name"])
            items.append(
                ProposalItem(
                    name=row["name"], suggested_primary_id=tag_id, suggested_primary_name=self._primary_name(tag_id), file_count=row["files"],
                    confidence=row["confidence"], examples=self._examples(row["name"]),
                )
            )
        return ProposalPage(items=items, total=self.total(), has_more=len(rows) > limit)

    def approve(self, raw_name: str, choice: ApprovalChoice) -> int:
        """Decide the proposal, and return how many proposals are still waiting. Raises ProposalNotFound, TagNotFound,
        TagNameClash or InvalidTagName, changing nothing."""
        name = normal_form(raw_name)
        with self._db.transaction() as conn:
            links = conn.execute("SELECT file_id, confidence FROM tagging_proposals WHERE name = ?", (name,)).fetchall()
            if not links:
                raise ProposalNotFound(name)
            tag_id = self._target(name, choice)
            if tag_id is None:
                tag_id = self._tags.create_within(conn, name)
            else:
                self._tags.add_alias_within(conn, tag_id, name)  # the alias is never put on a file: only its tag is
            conn.executemany(
                "INSERT INTO tagging_file_tags (file_id, tag_id, confidence, state, decided) VALUES (?, ?, ?, ?, 1) "
                "ON CONFLICT (file_id, tag_id) DO UPDATE SET confidence = max(confidence, excluded.confidence), state = excluded.state, decided = 1",
                [(link["file_id"], tag_id, link["confidence"], APPLIED) for link in links],
            )
            conn.execute("DELETE FROM tagging_proposals WHERE name = ?", (name,))
        self._release([link["file_id"] for link in links])
        return self.total()

    def reject(self, raw_name: str) -> int:
        """Remove the proposal and remember its wording, and return how many proposals are still waiting. Raises ProposalNotFound, changing nothing."""
        name = normal_form(raw_name)
        with self._db.transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO rejected_proposals (name) VALUES (?)", (name,))
            file_ids = [row["file_id"] for row in conn.execute("SELECT file_id FROM tagging_proposals WHERE name = ?", (name,)).fetchall()]
            if conn.execute("DELETE FROM tagging_proposals WHERE name = ?", (name,)).rowcount == 0:
                raise ProposalNotFound(name)
        self._release(file_ids)
        return self.total()

    def _release(self, file_ids: list[int]) -> None:
        if self._proxies is not None:
            self._proxies.release_if_settled(file_ids)

    def _target(self, name: str, choice: ApprovalChoice) -> int | None:
        """The tag to make the wording an alias of, or None to make it a tag of its own."""
        if isinstance(choice, RewriteTo):
            return choice.tag_id
        if isinstance(choice, UseSuggestion):
            return self._suggestions([name]).get(name)
        return None

    def _suggestions(self, names: list[str]) -> dict[str, int]:
        if not names:
            return {}
        counts: dict[str, Counter[int]] = {}
        for row in self._db.query(_SUGGESTIONS.format(marks=",".join("?" * len(names))), names):
            counts.setdefault(row["name"], Counter())[row["tag_id"]] = row["n"]
        return {name: tag_id for name, per_tag in counts.items() if (tag_id := _most_frequent(per_tag)) is not None}

    def _primary_name(self, tag_id: int | None) -> str | None:
        if tag_id is None:
            return None
        rows = self._db.query("SELECT name FROM tag_names WHERE tag_id = ? AND is_primary = 1", (tag_id,))
        return rows[0]["name"] if rows else None

    def _examples(self, name: str) -> list[str]:
        rows = self._db.query(
            "SELECT f.path AS path FROM tagging_proposals p JOIN tagging_files f ON f.id = p.file_id WHERE p.name = ? ORDER BY p.confidence DESC, p.file_id DESC LIMIT ?",
            (name, EXAMPLES),
        )
        return [os.path.basename(row["path"]) for row in rows]
