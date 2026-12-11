from __future__ import annotations

import os
import stat
from typing import NamedTuple

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.clock import Clock

from .file_repository import FileAlreadyRegistered, FileRepository, TaggedFile
from .fingerprint import fingerprint
from .folder_repository import TaggingFolder
from .media_files import MediaKind, find_media


class FolderUnreadable(Exception):
    """The folder is there but cannot be listed (for example no permission). Nothing is marked missing then, as the files may well still be in it."""

    def __init__(self, path: str, reason: str) -> None:
        super().__init__(path)
        self.reason = reason


class ScanResult(CamelModel):
    new: int = 0
    moved: int = 0
    already_known: int = 0
    duplicate_copies: int = 0  # a second path with the same contents as a file already registered; only the first is kept
    unreadable: int = 0
    missing: int = 0  # files newly marked missing: registered in this folder and not found in it now
    found_again: int = 0  # files that were marked missing and are in this folder again
    folder_found: bool = True  # False when the folder itself is not on disk (for example its drive is unplugged): all its files are then marked missing
    incomplete: bool = False  # True when some part of the folder could not be read, so no file was marked missing
    empty_folder: bool = False  # True when the folder has no media files at all but files are registered in it: nothing is marked missing, as its drive may not be connected


class FolderScanner:
    """Registers the videos and images in a Tagging folder, recognising files it has seen before by their fingerprint."""

    def __init__(self, files: FileRepository, clock: Clock) -> None:
        self._files = files
        self._clock = clock

    def scan(self, folder: TaggingFolder) -> ScanResult:
        """Register the folder's files, then mark missing the files registered in it that are not in it now. Raises FolderUnreadable, marking nothing,
        when the folder cannot be listed. A scan that raises part way marks nothing, and no scan ever deletes a file record or a tag."""
        if not _is_listable(folder.path):
            return ScanResult(folder_found=False, missing=self._files.mark_folder_missing(folder.id))
        result = ScanResult()
        by_fingerprint: dict[str, list[_Found]] = {}
        seen: set[str] = set()  # every path found, including those that could not be read: such a file is there
        unreadable_places: list[OSError] = []
        found_again: list[int] = []
        for path, kind in find_media(folder.path, on_error=unreadable_places.append):
            seen.add(path)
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
                elif known.missing:
                    found_again.append(known.id)
                result.already_known += 1
            elif _still_holds(known.path, digest):
                result.duplicate_copies += 1  # the registered file is still where it was, so this is a copy
            else:
                self._files.move(known.id, path=path, folder_id=folder.id)  # the new path takes over the record, and a missing mark goes
                result.moved += 1
        result.found_again = self._files.mark_found(found_again)
        if unreadable_places:
            result.incomplete = True  # a file in a part that could not be read may still be there
        else:
            registered = self._files.registered_in(folder.id)
            if not seen and registered:
                result.empty_folder = True  # for example the empty mount point of an unplugged drive: all of it gone at once is more likely a drive than a clean-out
            else:
                result.missing = self._files.mark_missing([file.id for file in registered if file.path not in seen])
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


def _is_listable(path: str) -> bool:
    """Whether the folder can be listed. False when it is not there at all (or is not a folder). Raises FolderUnreadable when it is there but cannot be read."""
    try:
        if not stat.S_ISDIR(os.stat(path).st_mode):
            return False
        with os.scandir(path):
            return True
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as error:
        raise FolderUnreadable(path, error.strerror or type(error).__name__) from error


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
