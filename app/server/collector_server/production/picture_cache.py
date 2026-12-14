from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass

from collector_server.shared.cleanup import remove_oldest

CACHE_LIMIT_BYTES = 500 * 1024 * 1024  # past this size the oldest pictures are removed
PLACEHOLDER_MEDIA_TYPE = "image/svg+xml"


def _placeholder(message: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">'
        '<rect width="640" height="360" fill="#2a2a2a"/>'
        f'<text x="320" y="180" fill="#bbbbbb" font-family="sans-serif" font-size="32" text-anchor="middle">{message}</text>'
        "</svg>"
    )


PLACEHOLDER = _placeholder("Clip not available")
WORKER_UNREACHABLE_PLACEHOLDER = _placeholder("Worker unreachable")  # shown when the worker holding the clip cannot be reached

# The picture families. A batch's thumbnail, a card's thumbnail and a still are kept apart by family.
BATCH = "batch"
CARD = "card"
STILL = "still"


@dataclass(frozen=True)
class PictureSpec:
    """Which picture of a clip: its family (BATCH, CARD or STILL) and the variant that tells apart pictures of one family."""

    family: str
    variant: str


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]


class PictureCache:
    """Thumbnails and stills, kept in one folder. A picture is keyed on the clip's path, its size and modified time,
    and a variant such as a frame time, so a changed clip gives a new picture. When the clip cannot be read, the newest
    picture kept for its path is used instead."""

    def __init__(self, root: str, limit_bytes: int | None = None) -> None:
        self.root = root
        self._limit_bytes = CACHE_LIMIT_BYTES if limit_bytes is None else limit_bytes

    def picture(self, *, path: str, spec: PictureSpec, source: str | None, make: Callable[[str], bool]) -> str | None:
        """The path of the picture of this clip, made when the clip can be read and nothing is cached for it yet.
        `path` names the clip for the fallback, `spec` is the picture, and `source` is the readable file or None.
        `make` writes the picture to the target it is given. Returns None when nothing can be shown."""
        prefix = f"{_digest(path)}-{_digest(spec.family)}-"
        info = _stat(source)
        if info is not None:
            target = os.path.join(self.root, prefix + _digest(f"{source}|{info.st_size}|{info.st_mtime_ns}|{spec.variant}") + ".jpg")
            if os.path.isfile(target):
                os.utime(target)  # recently used pictures are trimmed last
                return target
            os.makedirs(self.root, exist_ok=True)
            if make(target):
                self._trim(keep=target)
                return target
        return self._newest(prefix)

    def worker_picture(self, *, path: str, spec: PictureSpec, fingerprint: str, make: Callable[[], bytes | None]) -> str | None:
        """The path of the picture of a clip held on a worker. `fingerprint` is the clip's size and modified time there,
        so a changed clip gives a new picture. `make` returns the picture's bytes from the worker, or None when it cannot.
        Nothing but the picture is kept here. Falls back to the newest picture kept for the path, like picture()."""
        prefix = f"{_digest(path)}-{_digest(spec.family)}-"
        target = os.path.join(self.root, prefix + _digest(f"worker|{path}|{fingerprint}|{spec.variant}") + ".jpg")
        if os.path.isfile(target):
            os.utime(target)
            return target
        data = make()
        if data:
            os.makedirs(self.root, exist_ok=True)
            with open(target, "wb") as file:
                file.write(data)
            self._trim(keep=target)
            return target
        return self._newest(prefix)

    def cached(self, *, path: str, spec: PictureSpec) -> str | None:
        """The newest picture kept for this clip path and family, or None. For when the worker cannot be reached."""
        return self._newest(f"{_digest(path)}-{_digest(spec.family)}-")

    def _pictures(self) -> list[str]:
        if not os.path.isdir(self.root):
            return []
        return [os.path.join(self.root, name) for name in os.listdir(self.root) if name.endswith(".jpg") and os.path.isfile(os.path.join(self.root, name))]

    def _newest(self, prefix: str) -> str | None:
        found = [path for path in self._pictures() if os.path.basename(path).startswith(prefix)]
        return max(found, key=lambda path: os.stat(path).st_mtime_ns) if found else None

    def _trim(self, keep: str) -> None:
        """Removes the oldest pictures until the folder is under its limit. The picture just made is kept."""
        remove_oldest(self._pictures(), oldest_first=lambda path: (os.stat(path).st_mtime_ns, os.path.basename(path)), byte_limit=self._limit_bytes, keep=keep)


def _stat(source: str | None) -> os.stat_result | None:
    if source is None:
        return None
    try:
        return os.stat(source)
    except OSError:
        return None
