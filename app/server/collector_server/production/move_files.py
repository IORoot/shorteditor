from __future__ import annotations

import posixpath
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from collector_server.shared.worker import TransferError, WorkerUnreachable
from collector_server.shared.worker_files import LOCAL_FILES, Files, RemoteFiles

# Copies a batch's files between the NAS and a worker. Each file is copied with the raw binary transfer and checked by size;
# a copy of the wrong size, or one that fails, is removed and sent once more before the move gives up on the file.
TO_WORKER = "to_worker"  # the NAS is the source, the worker the destination
TO_NAS = "to_nas"  # the worker is the source, the NAS the destination
COPY_ATTEMPTS = 2  # a copy that fails is sent again once: two attempts in all
HEADROOM_PERCENT = 10  # the destination must have this much room over the files' total


class MoveError(Exception):
    """A file could not be copied, or the destination has no room for the move. The message names the file or the amount needed."""


@dataclass(frozen=True)
class MovePlan:
    count: int  # the number of files to copy
    total_bytes: int  # the sum of their sizes on the source
    space_needed: int  # total_bytes plus headroom, the room the destination must have free


def space_needed(total_bytes: int) -> int:
    """The room a destination must have free for `total_bytes` of copies: the total plus the headroom, rounded up."""
    return total_bytes + -(-total_bytes * HEADROOM_PERCENT // 100)


def list_files(files: Files, root: str) -> list[str]:
    """Every visible file under `root`, as a sorted posix path relative to it. Hidden files and folders are left out."""
    found: list[str] = []

    def walk(folder: str, prefix: str) -> None:
        for name in files.listdir(folder):
            if name.startswith("."):
                continue
            path = posixpath.join(folder, name)
            relative = f"{prefix}{name}"
            if files.isdir(path):
                walk(path, relative + "/")
            else:
                found.append(relative)

    walk(root, "")
    return sorted(found)


def move_files(
    worker,  # noqa: ANN001 - an SshWorker, or a stand-in with send_raw and fetch_raw
    direction: str,
    nas_root: str,
    worker_root: str,
    relatives: Iterable[str],
    *,
    nas: Files = LOCAL_FILES,
    dry_run: bool = False,
    log: Callable[[str], None] = lambda _: None,
    copied: Callable[[str], None] = lambda _: None,
) -> MovePlan:
    """Copies the files at `relatives` between `nas_root` on the NAS and `worker_root` on the worker, in the given direction,
    keeping their folder layout. A dry run returns the plan and copies nothing. A short destination refuses the move before
    any copy. A file that still fails its size check after its second attempt raises MoveError naming the file, with no partial
    copy left at the destination. `copied` is called with each destination path once its copy has been checked, so a caller
    never has to guess which files this move wrote. A worker that cannot be reached raises WorkerUnreachable."""
    relatives = list(relatives)
    remote = RemoteFiles(worker)
    if direction == TO_WORKER:
        source, source_root, destination, destination_root = nas, nas_root, remote, worker_root
    elif direction == TO_NAS:
        source, source_root, destination, destination_root = remote, worker_root, nas, nas_root
    else:
        raise ValueError(f"unknown direction {direction!r}")

    sizes = {relative: source.size(posixpath.join(source_root, relative)) for relative in relatives}
    total = sum(sizes.values())
    plan = MovePlan(count=len(relatives), total_bytes=total, space_needed=space_needed(total))
    if dry_run:
        return plan

    free = destination.free(destination_root)
    if free < plan.space_needed:
        raise MoveError(f"The destination needs {plan.space_needed} bytes free to take this move, but has {free}")

    for relative in relatives:
        source_path = posixpath.join(source_root, relative)
        destination_path = posixpath.join(destination_root, relative)
        destination.makedirs(posixpath.dirname(destination_path))
        log(f"Copying {relative} ({sizes[relative]} bytes)")
        _copy_checked(worker, direction, source_path, destination, destination_path, sizes[relative], relative)
        copied(destination_path)
    return plan


def _copy_checked(worker, direction: str, source_path: str, destination: Files, destination_path: str, size: int, relative: str) -> None:  # noqa: ANN001
    problem = "no copy was made"
    for _ in range(COPY_ATTEMPTS):
        try:
            if direction == TO_WORKER:
                worker.send_raw(source_path, destination_path, size)
            else:
                worker.fetch_raw(source_path, destination_path, size)
        except TransferError as error:
            problem = str(error)
            remove_quietly(destination, destination_path)
            continue
        except WorkerUnreachable as away:
            remove_quietly(destination, destination_path)
            raise WorkerUnreachable(f"the worker dropped while {relative} was being copied ({away})", away.reason) from away
        arrived = _size_or_none(destination, destination_path)
        if arrived == size:
            return
        problem = f"the copy is {arrived} bytes, the source is {size} bytes"
        remove_quietly(destination, destination_path)
    raise MoveError(f"{relative} could not be copied: {problem}")


def _size_or_none(files: Files, path: str) -> int | None:
    try:
        return files.size(path)
    except OSError:
        return None


def remove_quietly(files: Files, path: str) -> None:
    """Removes a file on the NAS or a worker, best effort. A copy that cannot be removed now is left behind: a retry overwrites
    it, and a batch move no longer points at it."""
    try:
        files.remove(path)
    except (OSError, WorkerUnreachable):
        pass
