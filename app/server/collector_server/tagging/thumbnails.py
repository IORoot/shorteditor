from __future__ import annotations

import glob
import hashlib
import os
import stat
import subprocess
import threading
from collections.abc import Callable, Iterable
from typing import NamedTuple

from collector_server.shared.frame_grab import run_grab

from .file_repository import TaggedFile

THUMB_WIDTH = 320  # pixels; the height follows the picture's shape
JPEG_SUFFIX = ".jpg"
TEMP_SUFFIX = ".tmp.jpg"  # a thumbnail being made is written under this, and renamed when whole; ffmpeg takes its format from the ending, so it stays .jpg
VIDEO_SECONDS: tuple[str | None, ...] = ("1", "0")  # a video's frame one second in, else its first frame (a clip shorter than a second), as production does
IMAGE_SECONDS: tuple[str | None, ...] = (None,)  # an image is one frame: it is read as it is, with no seek (ffmpeg writes nothing when it seeks into a still)
_JPEG_START = b"\xff\xd8\xff"  # every JPEG file begins with these bytes
_JPEG_END = b"\xff\xd9"  # and ends with this marker, so a file cut short by a failed run does not count as a picture
_NAME = "{digest}_{size}_{mtime}" + JPEG_SUFFIX  # the digest is 64 hex characters, so the names this cache makes are never another file's

GrabFrame = Callable[..., bool]


class Thumbnail(NamedTuple):
    data: bytes  # the JPEG
    tag: str  # names this version of the thumbnail (its file, size and modification time), for the response's ETag


def _digest(file_id: int, fingerprint: str) -> str:
    return hashlib.sha256(f"{file_id}\n{fingerprint}".encode("utf-8", "surrogatepass")).hexdigest()


def _remove(path: str) -> bool:
    """Remove the file if it is there. A file that cannot be removed is left, and never raises: a thumbnail is only a cache."""
    try:
        os.unlink(path)
        return True
    except OSError:
        return False


def _read(path: str) -> bytes | None:
    """The bytes of a whole JPEG at this path, or None when there is no such file or it is not a whole JPEG (a link is never followed)."""
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return None
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return None
    whole = data.startswith(_JPEG_START) and data.endswith(_JPEG_END)
    return data if whole else None


class ThumbnailCache:
    """The thumbnails of tagged files, made on demand and kept in one folder of the app's own data, never beside the originals.

    A thumbnail is named by a hash of the file's id and fingerprint, then its size and modification time, so a changed file gets a new name and the
    old one is removed when the new one is made. It is written under a temporary name and renamed when whole, so a thumbnail that exists is a complete one.
    Makings are one at a time for each file, so a file's thumbnail is made once; a making for one file never holds up another file's request, and a
    request that finds a thumbnail already kept never waits for a making."""

    def __init__(self, folder: str, grab: GrabFrame = run_grab) -> None:
        self._folder, self._grab = folder, grab
        self._locks: dict[str, threading.Lock] = {}  # one per digest, made on demand
        self._locks_guard = threading.Lock()  # held only to look up or add a lock in the table, never while making

    def _lock_for(self, digest: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(digest, threading.Lock())

    def read_or_make(self, file: TaggedFile) -> Thumbnail | None:
        """The file's thumbnail, made first if it has none for the file's current size and modification time. None when the file is not on disk,
        or no picture can be taken from it: nothing is made or left behind then. The file is only read."""
        try:
            status = os.stat(file.path)
        except OSError:
            return None
        if not stat.S_ISREG(status.st_mode):
            return None
        digest = _digest(file.id, file.fingerprint)
        name = _NAME.format(digest=digest, size=status.st_size, mtime=status.st_mtime_ns)
        data = _read(os.path.join(self._folder, name))
        if data is None:
            with self._lock_for(digest):
                data = _read(os.path.join(self._folder, name))  # another request may have made it while this one waited
                if data is None and self._make(file, digest, name):
                    data = _read(os.path.join(self._folder, name))
        return None if data is None else Thumbnail(data, name[: -len(JPEG_SUFFIX)])

    def discard_all(self, keys: Iterable[tuple[int, str]]) -> None:
        """Remove every thumbnail (whatever its size and modification time) of the files with these (id, fingerprint) keys. Never raises, and takes
        no lock, so it never waits for a making: a making in progress for one of these files fails to put its picture in place and leaves nothing.
        The one gap is a making that puts its picture in place just after this looks for files to remove; that picture is then kept until the
        file's next thumbnail replaces it, and is never served, as the file is gone from the library."""
        digests = {_digest(file_id, fingerprint) for file_id, fingerprint in keys}
        for name in self._names_of(digests):
            _remove(os.path.join(self._folder, name))

    def _make(self, file: TaggedFile, digest: str, name: str) -> bool:
        """Write the file's thumbnail under `name`, replacing its other versions. False when no picture could be taken; then no file is left."""
        target = os.path.join(self._folder, name)
        temporary = target[: -len(JPEG_SUFFIX)] + TEMP_SUFFIX
        seconds = VIDEO_SECONDS if file.kind == "video" else IMAGE_SECONDS
        try:
            os.makedirs(self._folder, exist_ok=True)
            for stale in self._names_of({digest}):
                if stale.endswith(TEMP_SUFFIX):  # left by a process that was stopped while making it
                    _remove(os.path.join(self._folder, stale))
            for at in seconds:
                _remove(temporary)
                try:
                    exited_cleanly = self._grab(
                        f"file:{file.path}", at, temporary, width=THUMB_WIDTH, pixel_format="yuvj420p", output_options=("-strict", "unofficial"),
                    )
                except (OSError, subprocess.SubprocessError):  # ffmpeg could not run, or ran too long: this moment gives no picture
                    continue
                if exited_cleanly and _read(temporary) is not None:  # ffmpeg reported success, and the file is a whole JPEG
                    os.replace(temporary, target)
                    for old in self._names_of({digest}):
                        if old != name:
                            _remove(os.path.join(self._folder, old))
                    return True
            return False
        except OSError:  # the folder cannot be made, or the picture cannot be put in place: no thumbnail, and nothing left behind
            return False
        finally:
            _remove(temporary)  # a temporary name that was not made whole, on every path out

    def _names_of(self, digests: set[str]) -> list[str]:
        """The names in the folder (plain files only, temporary ones included) that belong to these digests."""
        names: list[str] = []
        for digest in digests:
            for path in glob.glob(os.path.join(glob.escape(self._folder), glob.escape(digest) + "_*")):
                if os.path.isfile(path) and not os.path.islink(path):
                    names.append(os.path.basename(path))
        return names
