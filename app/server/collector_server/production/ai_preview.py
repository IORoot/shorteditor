"""The video the AI test modal previews. Only .mp4 and .mov files inside the batches' input and output folders, or the folder the
file picker browses, are served. Paths are resolved first, so a symlink that points out of an allowed folder is refused."""

from __future__ import annotations

import os
import threading
from collections import OrderedDict
from collections.abc import Iterable
from pathlib import Path

from .models import Batch

PREVIEW_SUFFIXES = (".mp4", ".mov")  # matched without regard to case
ALLOWED_FOLDER_LIMIT = 20


class FolderRefused(Exception):
    """The folder to allow is not an absolute path."""


class FolderMissing(Exception):
    """The folder to allow does not exist or is not a directory."""


class PreviewRefused(Exception):
    """The path is not a video, or lies outside the folders the preview may serve."""


class PreviewMissing(Exception):
    """The path is allowed but is a folder or has no file."""


class VideoFolderAllowance:
    """The folders the user has picked a video from, kept in memory only (cleared on restart). The newest replace the oldest."""

    def __init__(self, limit: int = ALLOWED_FOLDER_LIMIT) -> None:
        self._limit = limit
        self._folders: OrderedDict[str, None] = OrderedDict()
        self._lock = threading.Lock()

    def allow(self, folder: str) -> str:
        """Records the resolved folder and returns it. Raises FolderRefused or FolderMissing."""
        if not os.path.isabs(folder):
            raise FolderRefused("Folder must be an absolute path")
        real = os.path.realpath(folder)
        if not os.path.isdir(real):
            raise FolderMissing("Folder not found")
        with self._lock:
            self._folders.pop(real, None)
            self._folders[real] = None
            while len(self._folders) > self._limit:
                self._folders.popitem(last=False)
        return real

    def folders(self) -> list[str]:
        with self._lock:
            return list(self._folders)


def preview_roots(batches: Iterable[Batch], browse_root: str) -> list[str]:
    """The folders a preview may serve: each batch's input and output folder, and the folder the picker opens on."""
    roots = [folder for batch in batches for folder in (batch.input_folder, batch.output_root)]
    return [root for root in [*roots, browse_root] if root]


def preview_path(path: str, roots: list[str]) -> str:
    """The resolved path of a video inside one of the roots. Raises PreviewRefused, or PreviewMissing for a folder or a missing file."""
    if not os.path.isabs(path):
        raise PreviewRefused("Path must be absolute")
    real = os.path.realpath(path)
    if not real.lower().endswith(PREVIEW_SUFFIXES):
        raise PreviewRefused("Only .mp4 and .mov files can be previewed")
    if not any(_inside(real, os.path.realpath(root)) for root in roots):
        raise PreviewRefused("The video is outside the folders the preview can read")
    if not os.path.isfile(real):
        raise PreviewMissing("Video not found")
    return real


def _inside(path: str, root: str) -> bool:
    """A whole-component test: "/clips2/a.mp4" is not inside "/clips"."""
    return Path(path).is_relative_to(root)
