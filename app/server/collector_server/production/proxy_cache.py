from __future__ import annotations

import hashlib
import os
import shutil
from collections.abc import Callable

from collector_server.shared.cleanup import remove_oldest

PROXY_CACHE_LIMIT_BYTES = 10 * 1024 * 1024 * 1024  # past this size the least recently used files are removed

# The files kept for a clip, and the ending each one has.
PROXY = "proxy"
STRIP = "strip"
AI_PROXY = "ai_proxy"  # a clip encoded for the AI detect stage; kept per proxy settings (see ai_proxy.py)
_ENDINGS = {PROXY: ".mp4", STRIP: ".jpg", AI_PROXY: ".mp4"}


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]


class ProxyCache:
    """The timeline's low-resolution proxies and frame strips, made on a worker and kept on this computer, one folder per batch.
    A file is keyed on the clip's path on the worker and its size and modified time, so a changed clip gives a new file.
    Every use marks a file as recently used. When all the files together pass the size limit, the least recently used go first."""

    def __init__(self, root: str, limit_bytes: int | None = None) -> None:
        self.root = root
        self._limit_bytes = PROXY_CACHE_LIMIT_BYTES if limit_bytes is None else limit_bytes

    def fetch(self, *, batch_id: int, path: str, fingerprint: str, kind: str, make: Callable[[], bytes | None], variant: str = "") -> str | None:
        """The file of this kind for the clip, made by `make` (bytes from the worker) when nothing is kept for this version of it.
        `variant` names the settings a file was made at, so each setting keeps its own file.
        Falls back to the newest file kept for the path when `make` gives nothing. None when there is none."""
        prefix = self._prefix(path, kind, variant)
        target = os.path.join(self._folder(batch_id), prefix + _digest(self._key(path, fingerprint, variant)) + _ENDINGS[kind])
        if os.path.isfile(target):
            os.utime(target)  # recently used files are removed last
            return target
        data = make()
        if data:
            os.makedirs(self._folder(batch_id), exist_ok=True)
            with open(target, "wb") as file:
                file.write(data)
            self._trim(keep=target)
            return target
        return self.cached(batch_id=batch_id, path=path, kind=kind, variant=variant)

    def cached(self, *, batch_id: int, path: str, kind: str, variant: str = "") -> str | None:
        """The newest file kept for this clip path, kind and variant, marked as used, or None. For when the worker cannot be reached."""
        prefix = self._prefix(path, kind, variant)
        found = [file for file in self._files(self._folder(batch_id)) if os.path.basename(file).startswith(prefix)]
        if not found:
            return None
        newest = max(found, key=lambda file: os.stat(file).st_mtime_ns)
        os.utime(newest)
        return newest

    def remove_batch(self, batch_id: int) -> None:
        """Removes every file kept for the batch. Used when the batch is deleted."""
        shutil.rmtree(self._folder(batch_id), ignore_errors=True)

    def size(self) -> int:
        return sum(os.path.getsize(file) for file in self._all_files())

    def _folder(self, batch_id: int) -> str:
        return os.path.join(self.root, str(int(batch_id)))

    @staticmethod
    def _key(path: str, fingerprint: str, variant: str) -> str:
        return f"{path}|{fingerprint}" + (f"|{variant}" if variant else "")

    @staticmethod
    def _prefix(path: str, kind: str, variant: str = "") -> str:
        return f"{_digest(path)}-{kind}-" + (f"{_digest(variant)}-" if variant else "")

    @staticmethod
    def _files(folder: str) -> list[str]:
        if not os.path.isdir(folder):
            return []
        return [os.path.join(folder, name) for name in os.listdir(folder) if os.path.isfile(os.path.join(folder, name))]

    def _all_files(self) -> list[str]:
        if not os.path.isdir(self.root):
            return []
        return [file for name in os.listdir(self.root) for file in self._files(os.path.join(self.root, name))]

    def _trim(self, keep: str) -> None:
        """Removes the least recently used files until the cache is under its limit. The file just made is kept."""
        remove_oldest(self._all_files(), oldest_first=lambda file: (os.stat(file).st_mtime_ns, file), byte_limit=self._limit_bytes, keep=keep)
