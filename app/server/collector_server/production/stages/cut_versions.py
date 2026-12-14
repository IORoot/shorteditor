from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timezone

_LOCK = threading.RLock()  # cards run on several threads, and every change reads the file, edits it and writes it back
MAX_VERSIONS = 10  # shortcut: kept per clip piece; the oldest one no card has chosen goes first
PROMPT_SUMMARY = 80


def store_root(output_root: str) -> str:
    """Where the versions live: next to the results of the batches that share this output folder."""
    return os.path.join(output_root, ".detect-cache")


def key_for(clip: str, size: int, mtime: float, start: float, end: float, worker: str = "") -> str:
    """Names one clip piece. It changes when the file or the part changes, never when a prompt or the model does.
    A clip on a worker also names the worker, so its entry cannot match a local clip or another worker's with the same path."""
    parts = [clip, size, mtime, start, end]
    return hashlib.sha256(json.dumps([*parts, worker] if worker else parts).encode("utf-8")).hexdigest()


def _path(root: str, key: str) -> str:
    return os.path.join(root, key + ".versions.json")


def _read(root: str, key: str) -> dict:
    try:
        with open(_path(root, key), encoding="utf-8") as saved:
            data = json.load(saved)
        return {"next": int(data["next"]), "versions": list(data["versions"])}
    except (OSError, ValueError, TypeError, KeyError):
        return {"next": 1, "versions": []}


def _write(root: str, key: str, data: dict) -> None:
    os.makedirs(root, exist_ok=True)
    temporary = _path(root, key) + ".tmp"
    with open(temporary, "w", encoding="utf-8") as saved:
        json.dump(data, saved)
    os.replace(temporary, _path(root, key))  # a crash leaves the old file, never half of a new one


def list_versions(root: str, key: str) -> list[dict]:
    """Every version of a clip piece, oldest first. Each has number, created_at, model, prompt, ranges and chosen_by."""
    return _read(root, key)["versions"]


def add(root: str, key: str, model: str, prompt: str, ranges: list[tuple[float, float]]) -> int:
    """Store the model's raw answer as the next version and return its number. Past the limit, the oldest version no card chose is dropped."""
    with _LOCK:
        return _add(root, key, model, prompt, ranges)


def _add(root: str, key: str, model: str, prompt: str, ranges: list[tuple[float, float]]) -> int:
    data = _read(root, key)
    number = data["next"]
    data["next"] = number + 1
    data["versions"].append({"number": number, "created_at": datetime.now(timezone.utc).isoformat(), "model": model, "prompt": prompt[:PROMPT_SUMMARY],
                             "ranges": [[start, end] for start, end in ranges], "chosen_by": []})
    while len(data["versions"]) > MAX_VERSIONS:
        droppable = next((v for v in data["versions"] if not v["chosen_by"]), None)
        if droppable is None:
            break  # every version is in use by some card
        data["versions"].remove(droppable)
    _write(root, key, data)
    return number


def select(root: str, key: str, card: int, number: int) -> bool:
    """Make a version the one this card uses. False when there is no such version."""
    with _LOCK:
        return _select(root, key, card, number)


def _select(root: str, key: str, card: int, number: int) -> bool:
    data = _read(root, key)
    if not any(v["number"] == number for v in data["versions"]):
        return False
    for version in data["versions"]:
        chosen = [c for c in version["chosen_by"] if c != card]
        version["chosen_by"] = chosen + [card] if version["number"] == number else chosen
    _write(root, key, data)
    return True


def selected(root: str, key: str, card: int) -> int | None:
    """The version this card chose, or None when it has not chosen (or its choice was dropped)."""
    return next((v["number"] for v in _read(root, key)["versions"] if card in v["chosen_by"]), None)
