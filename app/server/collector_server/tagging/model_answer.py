from __future__ import annotations

import json
import math
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .tag_repository import is_valid_name, normal_form

# What the model is asked. Only tag names and the image are sent. The offered names go in at {TAGS}, one per line.
IMAGE_PROMPT = """Choose tags for this image, using names from the list below.
Pick the tags that clearly show in the image, and give each a confidence from 0 to 1.
If something clearly matters in the image but fits no tag in the list, you may propose a new tag for it, up to 3 in all.
A proposal has a short name, a confidence, and "suggestedPrimary": the name of the tag from the list it is another wording of,
or null when it is a genuinely new idea. A detail that deserves its own tag is a separate proposal.
For example "balancing on a rail" may be proposed with suggestedPrimary "balance", and "rail" proposed on its own.
Never put a name that is not in the list under "tags". If nothing fits, use empty lists.
Answer with only JSON in this form:
{"tags": [{"name": "tag-name", "confidence": 0.9}], "proposals": [{"name": "new-tag", "confidence": 0.7, "suggestedPrimary": "tag-name"}]}

Tags:
{TAGS}"""

MAX_PROPOSALS = 3  # proposals kept from one answer
MAX_PROPOSAL_ENTRIES = 50  # proposals read from one answer: more than any real answer holds, and bounds the work on a runaway reply


@dataclass(frozen=True)
class ChosenTag:
    name: str
    confidence: float


@dataclass(frozen=True)
class ProposedTag:
    """A new tag the model suggests. suggested_primary is the name of an existing tag it would rewrite to, or None for a new idea."""

    name: str
    confidence: float
    suggested_primary: str | None


@dataclass(frozen=True)
class ParsedAnswer:
    tags: list[ChosenTag]
    proposals: list[ProposedTag]


@dataclass(frozen=True)
class KnownNames:
    """The vocabulary an answer is read against, with every name in normal form."""

    offered: Collection[str]  # primary names the model was offered
    primaries: Collection[str]  # every primary name, offered or not
    aliases: Mapping[str, str]  # alias -> the primary name it rewrites to
    rejected: Collection[str]  # proposals the user rejected


def build_messages(offered_names: Sequence[str], image_data_url: str) -> list[dict[str, Any]]:
    prompt = IMAGE_PROMPT.replace("{TAGS}", "\n".join(f"- {name}" for name in offered_names))
    return [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": image_data_url}}]}]


def parse_answer(text: str, offered: Collection[str]) -> list[ChosenTag] | None:
    """The offered tags the model chose, best first, or None when the answer holds no readable list of tags.
    This is parse_reply for a vocabulary of offered tags only, leaving out any proposals."""
    parsed = parse_reply(text, KnownNames(offered=offered, primaries=offered, aliases={}, rejected=()))
    return None if parsed is None else parsed.tags


def parse_reply(text: str, known: KnownNames) -> ParsedAnswer | None:
    """What the model chose and proposed, or None when the answer holds nothing readable.

    The answer is a list of tags, or an object with a "tags" list and a "proposals" list. Names are compared in normal
    form. A tag that is not offered is dropped, and one that is an alias is rewritten to its tag when that is offered. A
    repeated name keeps its highest confidence. A confidence is held between 0 and 1; an entry whose confidence is missing
    or not a number is skipped. A proposal is dropped when its name is not a valid tag name, belongs to a tag that is not
    offered, or was rejected before; one that matches an offered tag or an alias becomes a tag result instead."""
    candidates = _candidates(text)
    if candidates is None:
        return None
    # Which candidate to take: models often put an example or a draft before the final answer. So prefer one that yields
    # at least one tag or proposal, and the last of those (the final answer usually comes last), looking first in the
    # ```fenced``` blocks, if any, and then anywhere. If none yields anything but one is well formed, nothing fits.
    for group in (candidates.fenced, candidates.anywhere):
        for candidate in reversed(group):
            parsed = _read(candidate, known)
            if parsed.tags or parsed.proposals:
                return parsed
    return ParsedAnswer([], [])


def _confidence(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    if not isinstance(value, (int, float)) or math.isnan(value):
        return None
    return min(1.0, max(0.0, float(value)))


@dataclass(frozen=True)
class _Candidate:
    tags: list[Any]  # the entries of the "tags" list (a bare list is all tags)
    proposals: list[Any]  # the entries of the "proposals" list


@dataclass(frozen=True)
class _Candidates:
    fenced: list[_Candidate]  # well-formed answers found inside ``` blocks, in order
    anywhere: list[_Candidate]  # well-formed answers found anywhere in the text, in order


_FENCE = re.compile(r"```[A-Za-z]*\s*(.*?)```", re.DOTALL)
MAX_TEXT = 200_000  # characters examined: more than any real answer needs, and bounds the work on a runaway reply
MAX_FAILED_DECODES = 200  # brackets that did not start a JSON value; past this the rest of the text is not worth reading


def _candidates(text: str) -> _Candidates | None:
    """Every well-formed answer in the text (a list of objects, or an object with a tags list or a proposals list), or None when there is none."""
    text = text[:MAX_TEXT]
    fenced = [entries for block in _FENCE.findall(text) for entries in _scan(block)]
    anywhere = _scan(text)
    return _Candidates(fenced, anywhere) if anywhere else None


def _scan(text: str) -> list[_Candidate]:
    decoder = json.JSONDecoder()
    found: list[_Candidate] = []
    failures = 0
    position = 0
    while failures < MAX_FAILED_DECODES:
        position = _next_bracket(text, position)
        if position < 0:
            break
        try:
            value, end = decoder.raw_decode(text, position)
        except (ValueError, RecursionError):
            failures += 1
            position += 1
            continue
        position = end  # skip past the decoded value rather than looking inside it
        candidate = _candidate(value)
        if candidate is not None:
            found.append(candidate)
    return found


def _candidate(value: Any) -> _Candidate | None:
    if isinstance(value, list):
        return _Candidate(value, []) if _are_objects(value) else None
    if not isinstance(value, dict):
        return None
    tags, proposals = value.get("tags"), value.get("proposals")
    tags_ok, proposals_ok = isinstance(tags, list) and _are_objects(tags), isinstance(proposals, list) and _are_objects(proposals)
    if not (tags_ok or proposals_ok):
        return None
    return _Candidate(tags if tags_ok else [], proposals[:MAX_PROPOSAL_ENTRIES] if proposals_ok else [])


def _are_objects(entries: list[Any]) -> bool:
    return all(isinstance(item, dict) for item in entries)


def _next_bracket(text: str, start: int) -> int:
    squares, braces = text.find("[", start), text.find("{", start)
    found = [index for index in (squares, braces) if index >= 0]
    return min(found) if found else -1


def _read(candidate: _Candidate, known: KnownNames) -> ParsedAnswer:
    best: dict[str, float] = {}  # offered primary name -> highest confidence

    def keep(primary: str, confidence: float) -> None:
        best[primary] = max(confidence, best.get(primary, 0.0))

    for entry in candidate.tags:
        name, confidence = _name_and_confidence(entry)
        primary = _offered_primary(name, known) if name is not None else None
        if primary is not None and confidence is not None:
            keep(primary, confidence)
    proposals: dict[str, ProposedTag] = {}
    for entry in candidate.proposals:
        name, confidence = _name_and_confidence(entry)
        if name is None or confidence is None or not is_valid_name(name):
            continue
        if name in known.offered or name in known.aliases:  # a tag already: a normal result, or nothing when its tag is not offered
            primary = _offered_primary(name, known)
            if primary is not None:
                keep(primary, confidence)
        elif name not in known.primaries and name not in known.rejected:
            previous = proposals.get(name)
            suggested = _suggested(entry.get("suggestedPrimary"), known)
            proposals[name] = ProposedTag(
                name, max(confidence, previous.confidence if previous else 0.0), previous.suggested_primary if previous and previous.suggested_primary else suggested
            )
    tags = [ChosenTag(name, confidence) for name, confidence in sorted(best.items(), key=lambda item: (-item[1], item[0]))]
    return ParsedAnswer(tags, sorted(proposals.values(), key=lambda p: (-p.confidence, p.name))[:MAX_PROPOSALS])


def _name_and_confidence(entry: Any) -> tuple[str | None, float | None]:
    if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
        return None, None
    return normal_form(entry["name"]), _confidence(entry.get("confidence"))


def _offered_primary(name: str, known: KnownNames) -> str | None:
    """The offered tag a name stands for: itself, or the tag it is an alias of, or None."""
    primary = name if name in known.offered else known.aliases.get(name)
    return primary if primary is not None and primary in known.offered else None


def _suggested(value: Any, known: KnownNames) -> str | None:
    """The suggested primary tag in normal form, or None when it is not the name of an offered tag: the model was only shown those."""
    if not isinstance(value, str):
        return None
    name = normal_form(value)
    return name if name in known.offered else None
