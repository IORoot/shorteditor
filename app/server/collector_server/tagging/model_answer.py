from __future__ import annotations

import json
import math
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from .tag_repository import normal_form

# What the model is asked. Only tag names and the image are sent. The offered names go in at {TAGS}, one per line.
IMAGE_PROMPT = """Choose tags for this image, using only names from the list below.
Pick the tags that clearly show in the image, and give each a confidence from 0 to 1.
Never use a name that is not in the list. If no tag fits, answer with an empty list.
Answer with only JSON in this form: [{"name": "tag-name", "confidence": 0.9}]

Tags:
{TAGS}"""


@dataclass(frozen=True)
class ChosenTag:
    name: str
    confidence: float


def build_messages(offered_names: Sequence[str], image_data_url: str) -> list[dict[str, Any]]:
    prompt = IMAGE_PROMPT.replace("{TAGS}", "\n".join(f"- {name}" for name in offered_names))
    return [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": image_data_url}}]}]


def parse_answer(text: str, offered: Collection[str]) -> list[ChosenTag] | None:
    """The offered tags the model chose, best first, or None when the answer holds no readable list of tags.

    Names are compared in normal form and anything not offered is dropped. A repeated name keeps its highest
    confidence. A confidence is held between 0 and 1; an entry whose confidence is missing or not a number is skipped."""
    candidates = _candidates(text)
    if candidates is None:
        return None
    # Which candidate to take: models often put an example or a draft before the final answer. So prefer one that yields
    # at least one offered tag, and the last of those (the final answer usually comes last), looking first in the
    # ```fenced``` blocks, if any, and then anywhere. If none yields a tag but one is well formed, no tag fits.
    for group in (candidates.fenced, candidates.anywhere):
        for entries in reversed(group):
            chosen = _chosen(entries, offered)
            if chosen:
                return chosen
    return []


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
class _Candidates:
    fenced: list[list[Any]]  # well-formed answers found inside ``` blocks, in order
    anywhere: list[list[Any]]  # well-formed answers found anywhere in the text, in order


_FENCE = re.compile(r"```[A-Za-z]*\s*(.*?)```", re.DOTALL)
MAX_TEXT = 200_000  # characters examined: more than any real answer needs, and bounds the work on a runaway reply
MAX_FAILED_DECODES = 200  # brackets that did not start a JSON value; past this the rest of the text is not worth reading


def _candidates(text: str) -> _Candidates | None:
    """Every well-formed answer in the text (a list of objects, or an object with a tags list), or None when there is none."""
    text = text[:MAX_TEXT]
    fenced = [entries for block in _FENCE.findall(text) for entries in _scan(block)]
    anywhere = _scan(text)
    return _Candidates(fenced, anywhere) if anywhere else None


def _scan(text: str) -> list[list[Any]]:
    decoder = json.JSONDecoder()
    found: list[list[Any]] = []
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
        if isinstance(value, dict):
            value = value.get("tags")
        if isinstance(value, list) and all(isinstance(item, dict) for item in value):
            found.append(value)
    return found


def _next_bracket(text: str, start: int) -> int:
    squares, braces = text.find("[", start), text.find("{", start)
    found = [index for index in (squares, braces) if index >= 0]
    return min(found) if found else -1


def _chosen(entries: list[Any], offered: Collection[str]) -> list[ChosenTag]:
    best: dict[str, float] = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            continue
        name = normal_form(entry["name"])
        confidence = _confidence(entry.get("confidence"))
        if name in offered and confidence is not None:
            best[name] = max(confidence, best.get(name, 0.0))
    return [ChosenTag(name, confidence) for name, confidence in sorted(best.items(), key=lambda item: (-item[1], item[0]))]
