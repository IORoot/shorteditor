from __future__ import annotations

import os
import posixpath
from collections.abc import Callable

from collector_server.shared.worker import FALLBACK, SshWorker, TransferError, WorkerUnreachable
from collector_server.shared.worker_files import LOCAL_FILES, RemoteFiles

from .models import PROCESS_ON_WORKER_MODE, Batch
from .stage_api import StageError
from .worker_store import ANY, DEFAULT_WORK_FOLDER

# A process_on_worker batch keeps its folders on the NAS. Each card's clips are copied to a scratch folder on its worker, rendered
# there, and only the final video is copied back into the batch's output folder on the NAS. The scratch folder is removed after.
SCRATCH_ROOT = DEFAULT_WORK_FOLDER  # for a worker with no folder of its own: one folder per batch, one per card inside it
INPUT_FOLDER = "input"  # the card's copied-in clips, inside its scratch folder
COPY_ATTEMPTS = 3  # a copy whose size does not match is removed and sent again this many times in all


def is_process_on_worker(batch: Batch) -> bool:
    return batch.mode == PROCESS_ON_WORKER_MODE


def scratch_paths(batch: Batch, pass_id: int, scratch_root: str = SCRATCH_ROOT) -> tuple[str, str]:
    """The batch's scratch folder on the worker, and the card's own folder inside it. The card's folder holds its input copies,
    its result folder and its work folder, so one removal clears everything the card left on the worker."""
    root = posixpath.join(scratch_root, str(batch.id))
    return root, posixpath.join(root, str(pass_id))


# A split's first card keeps the clips in its worker folder until its last part ends, and its part cards render from them.
# These are the statuses of a card that still needs those clips.
OPEN_STATUSES = ("queued", "held", "running", "paused", "blocked")
ABANDONED = "The split was abandoned, because one of its parts failed or was stopped. Run the first card of the split again to split the video again."


def split_cards(passes, split_id: int) -> list:  # noqa: ANN001 - a PassRepository
    """The first card of a split and its part cards, when they exist."""
    root = passes.get(split_id)
    return ([] if root is None else [root]) + passes.children(split_id)


def abandon_split(passes, split_id: int, now: str) -> None:  # noqa: ANN001 - a PassRepository
    """A part that fails or is stopped abandons its split. The parts that have not started are failed with a message, so they
    never run without their clips. Parts that are running are left to finish."""
    cards = split_cards(passes, split_id)
    if not any(card.status in ("failed", "stopped") for card in cards):
        return
    for card in cards:
        if card.status in ("queued", "held"):
            passes.update(card.id, only_if_status=card.status, status="failed", error=ABANDONED, finished_at=now)


def split_still_needs_copies(passes, split_id: int, now: str) -> bool:  # noqa: ANN001 - a PassRepository
    """Whether the clips in the first card's worker folder are still needed: a card of the split is running, or a card still to
    run or to run again is waiting on them. A split that was abandoned needs them only while a card of it still runs."""
    abandon_split(passes, split_id, now)
    cards = split_cards(passes, split_id)
    if any(card.status == "running" for card in cards):
        return True
    if any(card.status in ("failed", "stopped") for card in cards):
        return False
    return len(cards) > 1 and any(card.status in OPEN_STATUSES for card in cards)


def finished_stages(rows) -> int:  # noqa: ANN001 - StageRun rows, in order
    """How many stages from the start have finished. A part that was paused resumes after them."""
    count = 0
    for row in rows:
        if row.status != "done":
            break
        count += 1
    return count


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


def reserved_bytes(input_total: int, overlay: bool = False) -> int:
    """The space a card reserves on its worker when it starts: its input plus 50%, rounded up to a whole byte.
    A card that draws a template also reserves its input again, for the overlay clip sent to the worker."""
    held = (input_total * 3 + 1) // 2
    return held + input_total if overlay else held


def draws_overlay(steps, overrides: dict | None = None) -> bool:  # noqa: ANN001 - StageStep list
    """Whether this run lays a template over the video, so the worker needs room for the overlay clip."""
    chosen = None
    found = False
    for step in steps:
        if step.key == "template" and step.enabled:
            found = True
            chosen = step.settings.get("templateId", step.settings.get("template_id"))
    if not found:
        return False
    override = (overrides or {}).get("template") or {}
    if "templateId" in override or "template_id" in override:
        chosen = override.get("templateId", override.get("template_id"))
    return chosen is not None


def steps_for_reservation(card, batch, pipelines=None):  # noqa: ANN001
    """The steps this card will run, for deciding whether it needs room for an overlay clip."""
    pipeline_id = card.pipeline_id if card.pipeline_id is not None else batch.pipeline_id
    if pipeline_id is not None and pipelines is not None:
        ref = pipelines.get_pipeline(pipeline_id)
        if ref is not None:
            return ref.steps
    return card.steps_used or batch.steps


def smallest_reservation(passes, batches, worker_id: str, pipelines=None) -> int:  # noqa: ANN001 - a PassRepository and a BatchRepository
    """The least space a waiting process-on-worker card that may run on this worker reserves there, and at least one byte.
    A worker with less free than this cannot start any of them."""
    needs = []
    for card in passes.queued():
        batch = batches.get(card.batch_id)
        if card.split_of is None and batch is not None and is_process_on_worker(batch) and batch.run_on in (worker_id, ANY, FALLBACK):
            overlay = draws_overlay(steps_for_reservation(card, batch, pipelines), card.overrides)
            needs.append(reserved_bytes(input_bytes(card.folder or batch.input_folder), overlay=overlay))
    return max(1, min(needs, default=1))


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


def copy_file_to_worker(worker: SshWorker, path: str, destination: str, log: Callable[[str], None]) -> None:
    """Sends one local file to the worker through the same checked raw copy the card's clips use."""
    size = LOCAL_FILES.size(path)
    name = os.path.basename(path)
    log(f"Copying {name} to the worker ({size} bytes)")
    _copy_in_checked(worker, path, destination, size, name)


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
