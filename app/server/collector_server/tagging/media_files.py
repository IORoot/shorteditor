from __future__ import annotations

import os
import stat
from collections.abc import Callable, Iterator
from typing import Literal

MediaKind = Literal["video", "image"]
MEDIA_KINDS: tuple[MediaKind, ...] = ("video", "image")

_VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".m4v", ".mkv", ".avi", ".mts", ".mxf", ".webm"})
_IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif", ".tif", ".tiff", ".bmp"})


def media_kind(name: str) -> MediaKind | None:
    """Whether a file name is a video or an image, or neither."""
    extension = os.path.splitext(name)[1].lower()
    if extension in _VIDEO_EXTENSIONS:
        return "video"
    if extension in _IMAGE_EXTENSIONS:
        return "image"
    return None


def find_media(folder: str, on_error: Callable[[OSError], None] | None = None) -> Iterator[tuple[str, MediaKind]]:
    """The videos and images in a folder and its subfolders, in name order. Hidden files and folders, links and anything that is not a regular file are left out.
    on_error is told about each folder or file that could not be read (it is then missing from the answer); without it such things are skipped silently."""
    for current, subfolders, names in os.walk(folder, onerror=on_error):
        subfolders[:] = sorted(name for name in subfolders if not name.startswith("."))
        for name in sorted(names):
            kind = media_kind(name)
            if name.startswith(".") or kind is None:
                continue
            path = os.path.join(current, name)
            try:
                if stat.S_ISREG(os.lstat(path).st_mode):
                    yield path, kind
            except OSError as error:
                if on_error is not None:
                    on_error(error)
