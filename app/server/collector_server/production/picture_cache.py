from __future__ import annotations

import hashlib
import os
from collections.abc import Callable

CACHE_LIMIT_BYTES = 500 * 1024 * 1024  # past this size the oldest pictures are removed
PLACEHOLDER_MEDIA_TYPE = "image/svg+xml"
PLACEHOLDER = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">'
    '<rect width="640" height="360" fill="#2a2a2a"/>'
    '<text x="320" y="180" fill="#bbbbbb" font-family="sans-serif" font-size="32" text-anchor="middle">Clip not available</text>'
    "</svg>"
)


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]


class PictureCache:
    """Thumbnails and stills, kept in one folder. A picture is keyed on the clip's path, its size and modified time,
    and a variant such as a frame time, so a changed clip gives a new picture. When the clip cannot be read, the newest
    picture kept for its path is used instead."""

    def __init__(self, root: str) -> None:
        self.root = root
        self.limit_bytes = CACHE_LIMIT_BYTES

    def picture(self, *, path: str, family: str, variant: str, source: str | None, make: Callable[[str], bool]) -> str | None:
        """The path of the picture of this clip, made when the clip can be read and nothing is cached for it yet.
        `path` names the clip for the fallback, `family` is the kind of picture, and `source` is the readable file or None.
        `make` writes the picture to the target it is given. Returns None when nothing can be shown."""
        prefix = f"{_digest(path)}-{_digest(family)}-"
        info = _stat(source)
        if info is not None:
            target = os.path.join(self.root, prefix + _digest(f"{source}|{info.st_size}|{info.st_mtime_ns}|{variant}") + ".jpg")
            if os.path.isfile(target):
                os.utime(target)  # recently used pictures are trimmed last
                return target
            os.makedirs(self.root, exist_ok=True)
            if make(target):
                self._trim(keep=target)
                return target
        return self._newest(prefix)

    def _entries(self) -> list[os.DirEntry]:
        if not os.path.isdir(self.root):
            return []
        return [entry for entry in os.scandir(self.root) if entry.name.endswith(".jpg") and entry.is_file()]

    def _newest(self, prefix: str) -> str | None:
        found = [entry for entry in self._entries() if entry.name.startswith(prefix)]
        return max(found, key=lambda entry: entry.stat().st_mtime_ns).path if found else None

    def _trim(self, keep: str) -> None:
        """Removes the oldest pictures until the folder is under its limit. The picture just made is kept."""
        entries = sorted(self._entries(), key=lambda entry: (entry.stat().st_mtime_ns, entry.name))
        total = sum(entry.stat().st_size for entry in entries)
        for entry in entries:
            if total <= self.limit_bytes:
                break
            if entry.path != keep:
                total -= entry.stat().st_size
                os.remove(entry.path)


def _stat(source: str | None) -> os.stat_result | None:
    if source is None:
        return None
    try:
        return os.stat(source)
    except OSError:
        return None
