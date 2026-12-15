from __future__ import annotations

import os
import posixpath
from collections.abc import Callable

from collector_server.shared.worker import SshWorker, TransferError, WorkerUnreachable
from collector_server.shared.worker_files import LOCAL_FILES, RemoteFiles

from .models import Batch
from .stage_api import StageError

# A process_on_worker batch keeps its folders on the NAS. Each card's clips are copied to a scratch folder on its worker, rendered
# there, and only the final video is copied back into the batch's output folder on the NAS. The scratch folder is removed after.
PROCESS_ON_WORKER = "process_on_worker"
SCRATCH_ROOT = "/tmp/short-editor-process"  # on the worker: one folder per batch, one per card inside it
INPUT_FOLDER = "input"  # the card's copied-in clips, inside its scratch folder
COPY_ATTEMPTS = 3  # a copy whose size does not match is removed and sent again this many times in all


def is_process_on_worker(batch: Batch) -> bool:
    return getattr(batch, "mode", "normal") == PROCESS_ON_WORKER  # a batch with no mode is a normal batch


def scratch_paths(batch: Batch, pass_id: int, scratch_root: str = SCRATCH_ROOT) -> tuple[str, str]:
    """The batch's scratch folder on the worker, and the card's own folder inside it. The card's folder holds its input copies,
    its result folder and its work folder, so one removal clears everything the card left on the worker."""
    root = posixpath.join(scratch_root, str(batch.id))
    return root, posixpath.join(root, str(pass_id))


def clips_under(source: str) -> list[str]:
    """Every visible file under a card's source folder on this computer, in the order they were made."""
    found = []
    for folder, names, files in os.walk(source):
        names[:] = sorted(name for name in names if not name.startswith("."))
        found.extend(os.path.join(folder, name) for name in files if not name.startswith("."))
    found.sort(key=lambda path: (LOCAL_FILES.created(path), LOCAL_FILES.mtime(path), path))
    return found


def input_bytes(source: str) -> int:
    """The total size of the clips a card copies to its worker."""
    return sum(LOCAL_FILES.size(path) for path in clips_under(source))


def reserved_bytes(input_total: int) -> int:
    """The space a card reserves on its worker when it starts: its input plus 50%, rounded up to a whole byte."""
    return (input_total * 3 + 1) // 2


def copy_clips_in(worker: SshWorker, source: str, target: str, log: Callable[[str], None]) -> None:
    """Copies every file under the card's source folder to the same relative place under `target` on the worker, whole and as raw
    bytes. Clips are copied in the order they were made, so the worker sees the same creation order the NAS does. Each copy is
    checked against its source size on the NAS; a copy of the wrong size is removed and sent again."""
    if not LOCAL_FILES.isdir(source):
        raise StageError(f"The folder {source} does not exist")
    found = clips_under(source)
    remote = RemoteFiles(worker)
    remote.rmtree(target)  # a copy left by an earlier run is replaced, never mixed with this one
    remote.makedirs(target)
    for path in found:
        relative = os.path.relpath(path, source).replace(os.sep, "/")
        destination = posixpath.join(target, relative)
        size = LOCAL_FILES.size(path)
        log(f"Copying {relative} to the worker ({size} bytes)")
        _copy_in_checked(worker, path, destination, size, relative)


def _copy_in_checked(worker: SshWorker, path: str, destination: str, size: int, relative: str) -> None:
    remote = RemoteFiles(worker)
    problem = "no copy was made"
    for _ in range(COPY_ATTEMPTS):
        try:
            worker.send_raw(path, destination, size)
            arrived = _size_or_none(remote, destination)
        except TransferError as error:
            problem = str(error)
            continue  # send_raw has already removed the partial copy
        except WorkerUnreachable as away:  # the card waits; the copy starts again from the first clip when the worker is back
            raise WorkerUnreachable(f"the worker dropped while {relative} was being copied to it ({away})", away.reason) from away
        if arrived == size:
            return
        problem = f"the copy is {arrived} bytes, the source is {size} bytes"
        try:
            remote.remove(destination)
        except WorkerUnreachable as away:
            raise WorkerUnreachable(f"the worker dropped while {relative} was being copied to it ({away})", away.reason) from away
    raise StageError(f"{relative} could not be copied to the worker: {problem}")


def copy_video_back(worker: SshWorker, remote_path: str, local_path: str, log: Callable[[str], None]) -> int:
    """Copies the card's final video from the worker into its NAS output folder, and checks it against the worker's copy.
    A copy of the wrong size is removed and sent again. Returns the size that was checked."""
    expected = _size_or_none(RemoteFiles(worker), remote_path)
    if expected is None:
        raise StageError("The final video cannot be read on the worker")
    problem = "no copy was made"
    for _ in range(COPY_ATTEMPTS):
        try:
            worker.fetch_raw(remote_path, local_path, expected)
        except TransferError as error:
            problem = str(error)
            continue  # fetch_raw has already removed the partial copy
        except WorkerUnreachable as away:  # the card waits; the video is copied again from the first clip when the worker is back
            raise WorkerUnreachable(f"the worker dropped while the final video was being copied to the NAS ({away})", away.reason) from away
        arrived = _size_or_none(LOCAL_FILES, local_path)
        if arrived == expected:
            log(f"Final video copied to the NAS ({expected} bytes)")
            return expected
        problem = f"the copy is {arrived} bytes, the worker's file is {expected} bytes"
        LOCAL_FILES.remove(local_path)
    raise StageError(f"The final video could not be copied to the NAS: {problem}")


def _size_or_none(files, path: str) -> int | None:  # noqa: ANN001 - a Files object
    try:
        return files.size(path)
    except OSError:
        return None
