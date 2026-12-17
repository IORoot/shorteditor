"""The AI detect log: one JSON entry for each model call the Detect action makes, and the reading of a model answer's intervals.
The runner writes the entries; the Detect action reads the answers. Neither depends on the other's module."""

from __future__ import annotations

import json
import re
from typing import Any

AI_DETECT_FIELDS = ("model", "mode", "chunk_start", "chunk_end", "overlap", "attempt", "frames", "proxy", "intervals", "error")


def ai_detect_record(call: dict) -> dict:
    """One AI detect log entry as a dict: the model call's details, each raw answer with its parsed sections, and its intervals.
    The call record holds neither the API key nor the prompt, so neither can be written."""
    body = {name: call[name] for name in AI_DETECT_FIELDS}
    body["responses"] = [{"text": answer["text"], "finish": answer["finish"], "sections": read_sections(answer["text"])} for answer in call["answers"] if answer["text"] is not None]
    return body


def ai_detect_entry(call: dict) -> str:
    """The AI detect log entry as JSON text, for the log file."""
    return json.dumps(ai_detect_record(call))


def read_sections(text: str) -> list[Any] | None:
    """The list of intervals in the answer's JSON, or None when there is no readable list."""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    items = data.get("sections", data.get("actions"))
    return items if isinstance(items, list) else None
