from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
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

# The prompt for a video sent as several frames, answered frame by frame. {FRAMES} is the number of frames, {TAGS} the offered names.
VIDEO_PROMPT = """These {FRAMES} frames are taken from one video, in time order (frame 1 is the earliest).
For each frame, list the tags from the list below that clearly show in it. Use only names from the list. If nothing fits a frame, give it an empty list.
Proposing a new tag is rare: only when something clearly matters in a frame but fits no tag in the list, and at most 3 per frame.
A proposal has a short name and "suggestedPrimary": the name of the tag from the list it is another wording of, or null when it is a genuinely new idea.
Answer with only JSON in this form, with one entry for each frame:
{"frames": [{"frame": 1, "tags": ["tag-name"], "proposals": [{"name": "new-tag", "suggestedPrimary": "tag-name"}]}]}

Tags:
{TAGS}"""

# The prompt for a whole video sent as one low-resolution proxy, answered like an image. {TAGS} is the offered names.
PROXY_PROMPT = """This is one low-resolution video. Choose tags for the whole video, using names from the list below.
Pick the tags that clearly show in the video, and give each a confidence from 0 to 1.
If something clearly matters in the video but fits no tag in the list, you may propose a new tag for it, up to 3 in all.
A proposal has a short name, a confidence, and "suggestedPrimary": the name of the tag from the list it is another wording of,
or null when it is a genuinely new idea. A detail that deserves its own tag is a separate proposal.
Never put a name that is not in the list under "tags". If nothing fits, use empty lists.
Answer with only JSON in this form:
{"tags": [{"name": "tag-name", "confidence": 0.9}], "proposals": [{"name": "new-tag", "confidence": 0.7, "suggestedPrimary": "tag-name"}]}

Tags:
{TAGS}"""

MAX_PROPOSALS = 3  # proposals kept from one answer
MAX_FRAME_PROPOSALS = 3  # proposals read from one frame of a video answer
MAX_FRAME_ENTRIES = 100  # frame entries read from one video answer: more than the most frames that are ever sent
MAX_FRAME_TAG_ENTRIES = 200  # tags read from one frame entry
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


def build_video_messages(offered_names: Sequence[str], frame_data_urls: Sequence[str]) -> list[dict[str, Any]]:
    """One request holding every frame of a video, in time order, after the prompt that asks for an answer for each frame."""
    prompt = VIDEO_PROMPT.replace("{FRAMES}", str(len(frame_data_urls))).replace("{TAGS}", "\n".join(f"- {name}" for name in offered_names))
    frames = [{"type": "image_url", "image_url": {"url": url}} for url in frame_data_urls]
    return [{"role": "user", "content": [{"type": "text", "text": prompt}, *frames]}]


def build_proxy_messages(offered_names: Sequence[str], video_data_url: str) -> list[dict[str, Any]]:
    """One request holding the proxy video, as OpenRouter's video part, after the prompt."""
    prompt = PROXY_PROMPT.replace("{TAGS}", "\n".join(f"- {name}" for name in offered_names))
    return [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "video_url", "video_url": {"url": video_data_url}}]}]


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
    candidates = _candidates(text, _candidate)
    return None if candidates is None else _best(candidates, lambda candidate: _read(candidate, known))


def _best(candidates: _Candidates, read: Callable[[Any], ParsedAnswer]) -> ParsedAnswer:
    # Which candidate to take: models often put an example or a draft before the final answer. So prefer one that yields
    # at least one tag or proposal, and the last of those (the final answer usually comes last), looking first in the
    # ```fenced``` blocks, if any, and then anywhere. If none yields anything but one is well formed, nothing fits.
    for group in (candidates.fenced, candidates.anywhere):
        for candidate in reversed(group):
            parsed = read(candidate)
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
    fenced: list[Any]  # well-formed answers found inside ``` blocks, in order
    anywhere: list[Any]  # well-formed answers found anywhere in the text, in order


_FENCE = re.compile(r"```[A-Za-z]*\s*(.*?)```", re.DOTALL)
MAX_TEXT = 200_000  # characters examined: more than any real answer needs, and bounds the work on a runaway reply
MAX_FAILED_DECODES = 200  # brackets that did not start a JSON value; past this the rest of the text is not worth reading


def _candidates(text: str, make: Callable[[Any], Any | None]) -> _Candidates | None:
    """Every well-formed answer in the text, as make reads each JSON value (None for a value that is not one), or None when there is none."""
    text = text[:MAX_TEXT]
    fenced = [entries for block in _FENCE.findall(text) for entries in _scan(block, make)]
    anywhere = _scan(text, make)
    return _Candidates(fenced, anywhere) if anywhere else None


def _scan(text: str, make: Callable[[Any], Any | None]) -> list[Any]:
    decoder = json.JSONDecoder()
    found: list[Any] = []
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
        candidate = make(value)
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
        if name is None or confidence is None:
            continue
        outcome = _proposal_outcome(name, known)
        if outcome.tag is not None:
            keep(outcome.tag, confidence)
        elif outcome.is_new:
            previous = proposals.get(name)
            suggested = _suggested(entry.get("suggestedPrimary"), known)
            proposals[name] = ProposedTag(
                name, max(confidence, previous.confidence if previous else 0.0), previous.suggested_primary if previous and previous.suggested_primary else suggested
            )
    tags = [ChosenTag(name, confidence) for name, confidence in sorted(best.items(), key=lambda item: (-item[1], item[0]))]
    return ParsedAnswer(tags, sorted(proposals.values(), key=lambda p: (-p.confidence, p.name))[:MAX_PROPOSALS])


@dataclass(frozen=True)
class _ProposalOutcome:
    tag: str | None  # the offered tag the proposed name already is (or is an alias of): a normal result
    is_new: bool  # the name is a genuinely new proposal. Neither: it is dropped.


def _proposal_outcome(name: str, known: KnownNames) -> _ProposalOutcome:
    """What a proposed name (in normal form) comes to: an offered tag already, a new proposal, or nothing (not a valid
    name, a tag that is not offered, or a name rejected before)."""
    if not is_valid_name(name):
        return _ProposalOutcome(None, False)
    if name in known.offered or name in known.aliases:  # a tag already, or nothing when its tag is not offered
        return _ProposalOutcome(_offered_primary(name, known), False)
    return _ProposalOutcome(None, name not in known.primaries and name not in known.rejected)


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


# --- a video answered frame by frame ---


@dataclass(frozen=True)
class _FrameCandidate:
    frames: list[dict[str, Any]]  # the entries of the "frames" list (a bare list of objects with a "frame" is all frames)


def share_of_frames(shown: Iterable[Collection[str]], frame_count: int) -> list[ChosenTag]:
    """Each tag that shows in at least one frame, with the share of the frame_count frames it shows in as its confidence, best first (equal shares by name).
    shown holds the tags showing in each frame that showed any; frames that are not in it show nothing, and count in the share."""
    counts: dict[str, int] = {}
    for tags in shown:
        for tag in tags:
            counts[tag] = counts.get(tag, 0) + 1
    return [ChosenTag(name, count / frame_count) for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


def parse_frames_reply(text: str, known: KnownNames, frame_count: int) -> ParsedAnswer | None:
    """What the model chose and proposed for a video sent as frame_count frames, or None when the answer holds no list of frames.

    The answer is an object with a "frames" list, each entry giving its "frame" number (1 to frame_count), the "tags" shown
    in it (names, or objects with a "name") and its "proposals". A tag's confidence is the share of the frame_count frames
    whose tags include it, and a proposal's is the share that proposed it. Frames missing from the answer show nothing, and
    count in the share; entries for frame numbers outside 1 to frame_count are ignored; entries for one frame are merged.
    Names go through the same rules as in parse_reply."""
    candidates = _candidates(text, _frame_candidate)
    return None if candidates is None else _best(candidates, lambda candidate: _read_frames(candidate, known, frame_count))


def _frame_candidate(value: Any) -> _FrameCandidate | None:
    entries = value.get("frames") if isinstance(value, dict) else value
    if not isinstance(entries, list) or not _are_objects(entries):
        return None
    if isinstance(value, list) and not all("frame" in entry for entry in entries):  # a bare list is a frame list only when its entries say which frame
        return None
    return _FrameCandidate(entries[:MAX_FRAME_ENTRIES])


MAX_FRAME_NUMBER_TEXT = 6  # characters in a frame number written as text: far more than the most frames that are ever sent


def _frame_number(value: Any) -> int | None:
    """The frame number a value stands for, or None when it is not a whole number (including text that is too long to be one, and floats that are huge or not finite)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip()
        if len(value) > MAX_FRAME_NUMBER_TEXT or not value.isdecimal():
            return None
        return int(value)
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and value.is_integer() else None
    return value if isinstance(value, int) else None


def _read_frames(candidate: _FrameCandidate, known: KnownNames, frame_count: int) -> ParsedAnswer:
    shown: dict[int, set[str]] = {}  # frame number -> offered tags showing in it
    proposed: dict[int, dict[str, str | None]] = {}  # frame number -> proposed name -> its suggested primary
    for entry in candidate.frames:
        number = _frame_number(entry.get("frame"))
        if number is None or not 1 <= number <= frame_count:
            continue
        tags, proposals = shown.setdefault(number, set()), proposed.setdefault(number, {})
        for name in _tag_names(entry.get("tags")):
            primary = _offered_primary(name, known)
            if primary is not None:
                tags.add(primary)
        for item in (entry.get("proposals") if isinstance(entry.get("proposals"), list) else [])[:MAX_PROPOSAL_ENTRIES]:
            name = normal_form(item["name"]) if isinstance(item, dict) and isinstance(item.get("name"), str) else None
            if name is None:
                continue
            outcome = _proposal_outcome(name, known)
            if outcome.tag is not None:
                tags.add(outcome.tag)
            elif outcome.is_new and (name in proposals or len(proposals) < MAX_FRAME_PROPOSALS):
                proposals[name] = proposals.get(name) or _suggested(item.get("suggestedPrimary"), known)
    proposal_counts: dict[str, int] = {}
    suggestions: dict[str, str | None] = {}
    for proposals in proposed.values():
        for name, suggested in proposals.items():
            proposal_counts[name] = proposal_counts.get(name, 0) + 1
            suggestions[name] = suggestions.get(name) or suggested
    tags_out = share_of_frames(shown.values(), frame_count)
    proposals_out = [ProposedTag(name, count / frame_count, suggestions[name]) for name, count in sorted(proposal_counts.items(), key=lambda item: (-item[1], item[0]))]
    return ParsedAnswer(tags_out, proposals_out[:MAX_PROPOSALS])


def _tag_names(value: Any) -> list[str]:
    """The tag names in a frame's "tags" list, in normal form: each entry is a name, or an object with a "name"."""
    if not isinstance(value, list):
        return []
    names = [item if isinstance(item, str) else item.get("name") if isinstance(item, dict) else None for item in value[:MAX_FRAME_TAG_ENTRIES]]
    return [normal_form(name) for name in names if isinstance(name, str)]
