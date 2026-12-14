from __future__ import annotations

import json
from dataclasses import dataclass

from .worker import Worker

# Runs on the worker, one JSON object per line. A folder that cannot be read prints "error: <why>" and exits 2.
LISTING_SCRIPT = """
import json, os, sys
try:
    entries = list(os.scandir(sys.argv[1]))
except OSError as error:
    print("error: " + str(error.strerror or error))
    sys.exit(2)
for entry in entries:
    try:
        info = entry.stat()
        folder = entry.is_dir()
    except OSError:
        continue
    created = getattr(info, "st_birthtime", info.st_ctime)  # the creation time on macOS; elsewhere the last change, the nearest there is
    print(json.dumps({"name": entry.name, "folder": folder, "size": info.st_size, "modified": info.st_mtime, "created": created}))
"""
MISSING_FOLDER_EXIT = 2


class WorkerFolderMissing(Exception):
    """The path could not be read on the worker: it is not there, or it is not a folder the worker may open."""


@dataclass(frozen=True)
class WorkerFile:
    name: str
    size: int
    modified: float  # seconds since 1970
    created: float  # seconds since 1970


@dataclass(frozen=True)
class FolderListing:
    folders: list[str]
    files: list[WorkerFile]


def list_folder(worker: Worker, path: str) -> FolderListing:
    """The folders and files directly inside path on the worker, sorted by name.

    An unreachable worker or a refused key raises WorkerUnreachable with its reason; an unreadable path raises WorkerFolderMissing.
    """
    lines: list[str] = []
    code = worker.run(["python3", "-c", LISTING_SCRIPT, path], lines.append)
    if code != 0:
        reason = next((line for line in lines if line.startswith("error: ")), None)
        if code == MISSING_FOLDER_EXIT and reason:
            raise WorkerFolderMissing(f"{path}: {reason[len('error: '):]}")
        raise WorkerFolderMissing(f"could not list {path} on the worker (exit {code})")
    entries = [json.loads(line) for line in lines if line.startswith("{")]  # anything else is terminal noise
    folders = sorted(e["name"] for e in entries if e["folder"])
    files = sorted((WorkerFile(e["name"], int(e["size"]), e["modified"], e["created"]) for e in entries if not e["folder"]), key=lambda f: f.name)
    return FolderListing(folders=folders, files=files)
