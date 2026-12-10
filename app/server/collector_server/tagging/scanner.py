from __future__ import annotations

import os
from typing import NamedTuple

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.clock import Clock

from .file_repository import FileAlreadyRegistered, FileRepository, TaggedFile
from .fingerprint import fingerprint
from .folder_repository import TaggingFolder
from .media_files import MediaKind, find_media


class FolderMissing(Exception):
    pass


class ScanResult(CamelModel):
    new: int = 0
    moved: int = 0
    already_known: int = 0
    duplicate_copies: int = 0  # a second path with the same contents as a file already registered; only the first is kept
    unreadable: int = 0


class FolderScanner:
    """Registers the videos and images in a Tagging folder, recognising files it has seen before by their fingerprint."""

    def __init__(self, files: FileRepository, clock: Clock) -> None:
        self._files = files
        self._clock = clock

    def scan(self, folder: TaggingFolder) -> ScanResult:
        if not os.path.isdir(folder.path):
            raise FolderMissing(folder.path)
        result = ScanResult()
        by_fingerprint: dict[str, list[_Found]] = {}
        for path, kind in find_media(folder.path):
            try:
                found = _Found(path=path, kind=kind, size=os.path.getsize(path))
                digest = fingerprint(path)
            except OSError:
                result.unreadable += 1
                continue
            by_fingerprint.setdefault(digest, []).append(found)
        for digest, copies in by_fingerprint.items():
            known = self._files.find(digest)
            holder = _holder(copies, known)
            result.duplicate_copies += len(copies) - 1
            path, kind, size = holder.path, holder.kind, holder.size
            if known is None:
                try:
                    self._files.add(fingerprint=digest, path=path, folder_id=folder.id, size=size, kind=kind, first_seen_at=self._clock.now().isoformat())
                    result.new += 1
                    continue
                except FileAlreadyRegistered:  # another scan registered it since we looked
                    known = self._files.find(digest)
                    if known is None:
                        raise
            if _same_file(known.path, path):
                if known.path != path or known.folder_id != folder.id:
                    self._files.move(known.id, path=path, folder_id=folder.id)  # for example the folder was removed and added again
                result.already_known += 1
            elif _still_holds(known.path, digest):
                result.duplicate_copies += 1  # the registered file is still where it was, so this is a copy
            else:
                self._files.move(known.id, path=path, folder_id=folder.id)
                result.moved += 1
        return result


class _Found(NamedTuple):
    path: str
    kind: MediaKind
    size: int


def _holder(copies: list[_Found], known: TaggedFile | None) -> _Found:
    """The path that stands for a fingerprint: the registered file where it still is, else the first found."""
    if known is not None:
        for found in copies:
            if found.path == known.path:
                return found
        for found in copies:
            if _same_file(known.path, found.path):
                return found
    return copies[0]


def _same_file(registered: str, found: str) -> bool:
    try:
        return registered == found or os.path.samefile(registered, found)
    except OSError:
        return False


def _still_holds(path: str, digest: str) -> bool:
    try:
        return fingerprint(path) == digest
    except OSError:
        return False
