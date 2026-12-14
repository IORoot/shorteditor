from __future__ import annotations

import os
from collections.abc import Callable, Iterable
from typing import Any


def remove_oldest(
    paths: Iterable[str],
    *,
    oldest_first: Callable[[str], Any],
    keep_count: int | None = None,
    byte_limit: int | None = None,
    keep: str | None = None,
) -> None:
    """Delete the oldest files until at most `keep_count` are left and their total size is within `byte_limit`.
    Either limit may be None. The file named `keep` is never deleted."""
    ordered = sorted(paths, key=oldest_first)
    total = sum(os.path.getsize(path) for path in ordered) if byte_limit is not None else 0
    left = len(ordered)
    for path in ordered:
        over_count = keep_count is not None and left > keep_count
        over_bytes = byte_limit is not None and total > byte_limit
        if not (over_count or over_bytes):
            break
        if path == keep:
            continue
        if byte_limit is not None:
            total -= os.path.getsize(path)
        left -= 1
        os.remove(path)
