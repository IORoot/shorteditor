from __future__ import annotations

import hashlib
import os
import re
import threading
from collections.abc import Callable, Iterable
from itertools import islice

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database

from .file_repository import REVIEW
from .proxy_video import PROXY_QUALITIES

PROXY_SUFFIX = ".mp4"
TEMP_SUFFIX = ".tmp"  # a proxy being made has this after its name, and is renamed when whole
_OWN_NAME = re.compile(r"^[0-9a-f]{64}\.mp4(\.tmp)?$")  # the only names this cache makes, so clearing touches nothing else
_ID_CHUNK = 500  # file ids per database query, well under SQLite's limit on variables

# Files among the given ids with nothing waiting for the user: no queued tag and no proposed tag.
_SETTLED = (
    "SELECT f.fingerprint AS fingerprint FROM tagging_files f WHERE f.id IN ({marks}) "
    "AND NOT EXISTS (SELECT 1 FROM tagging_file_tags t WHERE t.file_id = f.id AND t.state = ?) "
    "AND NOT EXISTS (SELECT 1 FROM tagging_proposals p WHERE p.file_id = f.id)"
)


class ProxyTooLarge(Exception):
    """The proxy is bigger than the most that may be read. It has been removed."""

    def __init__(self, size: int) -> None:
        super().__init__(f"The proxy is {size} bytes")
        self.size = size


class ProxyCacheStats(CamelModel):
    count: int
    bytes: int


class ProxyCacheCleared(CamelModel):
    removed: int
    bytes: int


def _remove(path: str) -> bool:
    """Remove the file if it is there. A file that cannot be removed is left, and never raises: a proxy is only a cache."""
    try:
        os.unlink(path)
        return True
    except OSError:
        return False


def _usable(path: str) -> bool:
    return os.path.isfile(path) and not os.path.islink(path) and os.path.getsize(path) > 0


class ProxyCache:
    """The proxy videos made for tagging, kept in one folder of the app's own data, never beside the originals.

    A proxy is named by a hash of the file's fingerprint and the quality, so no name or path of an original is ever used.
    It is written under a temporary name and renamed when whole, so a proxy that exists is a complete one. Making is one at a time."""

    def __init__(self, folder: str, db: Database) -> None:
        self._folder, self._db = folder, db
        self._lock = threading.Lock()

    def path_for(self, fingerprint: str, quality: str) -> str:
        digest = hashlib.sha256(f"{fingerprint}\n{quality}".encode("utf-8", "surrogatepass")).hexdigest()
        return os.path.join(self._folder, digest + PROXY_SUFFIX)

    def get_or_make(self, fingerprint: str, quality: str, make: Callable[[str], None]) -> str:
        """The path of the file's proxy at this quality. It is made by make(temporary path) unless a whole one is already kept.
        Whatever make raises, no half-made file is left or used. The path may stop existing at once: use read_or_make to read it."""
        with self._lock:
            return self._ensure(fingerprint, quality, make)

    def read_or_make(self, fingerprint: str, quality: str, make: Callable[[str], None], max_bytes: int) -> bytes:
        """The bytes of the file's proxy, made as get_or_make does. Made and read under the lock, so a release or a clear cannot remove it between.
        A proxy over max_bytes is removed (it would be as big next time) and ProxyTooLarge is raised, before it is read."""
        with self._lock:
            path = self._ensure(fingerprint, quality, make)
            size = os.path.getsize(path)
            if size > max_bytes:
                _remove(path)
                raise ProxyTooLarge(size)
            with open(path, "rb") as handle:
                return handle.read()

    def _ensure(self, fingerprint: str, quality: str, make: Callable[[str], None]) -> str:
        target = self.path_for(fingerprint, quality)
        temporary = target + TEMP_SUFFIX
        if _usable(target):
            return target
        os.makedirs(self._folder, exist_ok=True)
        _remove(temporary)  # a half file left by a process that was stopped
        try:
            make(temporary)
            if not _usable(temporary):
                raise OSError("The proxy was not written")
            os.replace(temporary, target)
        except BaseException:
            _remove(temporary)
            raise
        return target

    def discard(self, fingerprint: str, quality: str) -> None:
        _remove(self.path_for(fingerprint, quality))

    def discard_all(self, fingerprints: Iterable[str]) -> None:
        """Remove the proxies (every quality) of the files with these fingerprints. Never raises because a file could not be removed."""
        with self._lock:
            for fingerprint in fingerprints:
                for quality in PROXY_QUALITIES:
                    _remove(self.path_for(fingerprint, quality))

    def release_if_settled(self, file_ids: Iterable[int]) -> None:
        """Remove the proxies (every quality) of those files that have nothing waiting for review: no queued tag and no proposed tag.
        Never raises because a file could not be removed."""
        ids = list(dict.fromkeys(file_ids))
        iterator = iter(ids)
        with self._lock:  # so a proxy being made for one of them is either whole before this looks, or made after and left to its own check
            while chunk := list(islice(iterator, _ID_CHUNK)):
                for row in self._db.query(_SETTLED.format(marks=",".join("?" * len(chunk))), (*chunk, REVIEW)):
                    for quality in PROXY_QUALITIES:
                        _remove(self.path_for(row["fingerprint"], quality))

    def stats(self) -> ProxyCacheStats:
        sizes = [size for name, size in self._own_files() if name.endswith(PROXY_SUFFIX)]
        return ProxyCacheStats(count=len(sizes), bytes=sum(sizes))

    def clear(self) -> ProxyCacheCleared:
        """Remove every proxy, and any half-made file, in the folder. Only plain files with this cache's own names directly in the folder are touched:
        a link, a subfolder or any other file is left alone, and nothing is followed out of the folder."""
        removed = freed = 0
        with self._lock:
            for name, size in self._own_files():
                if _remove(os.path.join(self._folder, name)):
                    removed, freed = removed + 1, freed + size
        return ProxyCacheCleared(removed=removed, bytes=freed)

    def _own_files(self) -> list[tuple[str, int]]:
        """The name and size of each plain file in the folder (not a link, not in a subfolder) that has one of this cache's names."""
        try:
            with os.scandir(self._folder) as entries:
                return [(e.name, e.stat(follow_symlinks=False).st_size) for e in entries if _OWN_NAME.match(e.name) and e.is_file(follow_symlinks=False)]
        except FileNotFoundError:
            return []
