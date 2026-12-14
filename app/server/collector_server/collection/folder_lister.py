from __future__ import annotations

import os
import posixpath
from collections.abc import Iterator

from ..shared.worker import Worker
from ..shared.worker_listing import WorkerFile, WorkerFolderMissing, list_folder


def is_visible(name: str) -> bool:
    """Hidden entries (a leading dot) are never collected, on any source."""
    return not name.startswith(".")


def walk_files(source: str, output: str) -> Iterator[tuple[str, int]]:
    """Every visible file under source, skipping hidden entries and the output folder."""
    skip = os.path.realpath(output) + os.sep if output else None
    for root, dirs, names in os.walk(source, followlinks=False):
        dirs[:] = [d for d in dirs if is_visible(d) and not (skip and (os.path.realpath(os.path.join(root, d)) + os.sep).startswith(skip))]
        for name in names:
            if is_visible(name):
                path = os.path.join(root, name)
                yield path, os.stat(path).st_size


def walk_worker_files(worker: Worker, source: str, output: str) -> Iterator[tuple[str, WorkerFile]]:
    """Every visible file under source on the worker, skipping hidden entries and the output folder: the same rules as walk_files.

    A subfolder that cannot be read is skipped, as os.walk skips one; the source folder itself must be readable.
    """
    skip = posixpath.normpath(output) if output else None
    root = posixpath.normpath(source)
    pending = [root]
    while pending:
        folder = pending.pop()
        try:
            listing = list_folder(worker, folder)
        except WorkerFolderMissing:
            if folder == root:
                raise
            continue
        for name in listing.folders:
            path = posixpath.join(folder, name)
            if is_visible(name) and path != skip:
                pending.append(path)
        for file in listing.files:
            if is_visible(file.name):
                yield posixpath.join(folder, file.name), file
