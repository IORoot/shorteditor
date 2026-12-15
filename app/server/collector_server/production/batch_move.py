from __future__ import annotations

import posixpath
from collections.abc import Callable, Sequence

from collector_server.shared.database import Database
from collector_server.shared.worker import Worker, WorkerUnreachable
from collector_server.shared.worker_files import LOCAL_FILES, Files, RemoteFiles

from .final_copy import final_batch_dir
from .models import NORMAL_MODE, PROCESS_ON_WORKER_MODE, Batch, Pass
from .move_files import TO_NAS, TO_WORKER, MoveError, MovePlan, list_files, move_files, space_needed
from .path_rewrite import Move, rewrite_stored_paths
from .output_paths import folder_name

# A move copies the batch's clips and finished videos first, then rewrites every stored path and the batch's own fields in one
# database transaction, and only after that removes the source copies. Any failure before the commit removes the destination
# copies the move wrote, and the batch is left as it was.
SOURCE_SUBFOLDER = "source"  # the NAS folder that holds a worker batch's clips: <output root>/<batch folder>/source


def nas_source_folder(output_root: str, batch: Batch) -> str:
    return posixpath.join(output_root, folder_name(batch), SOURCE_SUBFOLDER)


def _base_for(path: str, bases: Sequence[Move]) -> Move | None:
    """The move whose old root holds the path, the longest root winning when roots are nested."""
    matches = [(old, new) for old, new in bases if path == old.rstrip("/") or path.startswith(old.rstrip("/") + "/")]
    return max(matches, key=lambda move: len(move[0].rstrip("/"))) if matches else None


def _relative(path: str, root: str) -> str:
    return posixpath.relpath(path, root.rstrip("/"))


def move_batch_files(
    *,
    db: Database,
    update_batch: Callable[..., None],
    batch: Batch,
    cards: list[Pass],
    direction: str,
    worker: Worker,
    clip_base: str,
    new_input: str,
    output_bases: Sequence[Move],
    db_moves: Sequence[Move],
    fields: dict[str, str],
    dry_run: bool = False,
) -> MovePlan | None:
    """Moves the batch's files in one direction, then commits the new paths. `clip_base` is the batch's input folder on the
    source side and `new_input` where its clips go; `output_bases` maps each old output root to its new one. `fields` is the
    batch's new run_on, mode, input_folder and output_root, written in the same transaction as the path rewrite."""
    to_worker = direction == TO_WORKER
    src: Files = LOCAL_FILES if to_worker else RemoteFiles(worker)
    dst: Files = RemoteFiles(worker) if to_worker else LOCAL_FILES

    # the clips: every visible file under each card's folder, kept in its place under the input folder
    clip_relatives: set[str] = set()
    for card in cards:
        if not card.folder:
            continue
        if not src.isdir(card.folder):
            raise MoveError(f"The folder {card.folder} does not exist")
        if _base_for(card.folder, [(clip_base, new_input)]) is None:
            raise MoveError(f"The folder {card.folder} is not inside the batch's input folder")
        for relative in list_files(src, card.folder):
            clip_relatives.add(_relative(posixpath.join(card.folder, relative), clip_base))
    clips = sorted(clip_relatives)

    # the finished videos, grouped by the output root they sit under
    groups: dict[Move, list[str]] = {}
    for card in cards:
        if card.output is None:
            continue
        path = card.output.path
        base = _base_for(path, output_bases)
        if base is None:
            raise MoveError(f"The finished video {path} is not inside the batch's output folder")
        if not src.isfile(path):
            raise MoveError(f"The finished video {path} is missing")
        groups.setdefault(base, []).append(_relative(path, base[0]))
    outputs = [(base, sorted(set(relatives))) for base, relatives in groups.items()]

    # the room needed for everything, checked before the first copy: one total, with the headroom added once
    plans = [_move(worker, direction, clip_base, new_input, clips, dry_run=True)]
    plans += [_move(worker, direction, base[0], base[1], relatives, dry_run=True) for base, relatives in outputs]
    total = sum(plan.total_bytes for plan in plans)
    needed = space_needed(total)
    free = dst.free(new_input)
    if free < needed:
        raise MoveError(f"The destination needs {needed} bytes free to take this move, but has {free}")
    if dry_run:  # the amount to copy, and the room it needs: nothing has been copied
        return MovePlan(count=sum(plan.count for plan in plans), total_bytes=total, space_needed=needed)

    written: list[str] = []  # the destination paths this move has copied and checked: only these are removed on a failure
    source_paths = [posixpath.join(clip_base, relative) for relative in clips]
    for (old, new), relatives in outputs:
        source_paths += [posixpath.join(old, relative) for relative in relatives]

    try:
        if clips:
            _move(worker, direction, clip_base, new_input, clips, copied=written.append)
        for (old, new), relatives in outputs:
            _move(worker, direction, old, new, relatives, copied=written.append)
        with db.transaction():
            rewrite_stored_paths(db, db_moves, batch.id, [old for old, _ in output_bases])
            update_batch(batch.id, **fields)
    except BaseException:
        for path in written:
            _remove_quietly(dst, path)
        raise

    # the commit has happened: the source copies can go
    for path in source_paths:
        _remove_quietly(src, path)
    return None


def _move(worker: Worker, direction: str, source_root: str, destination_root: str, relatives: list[str], dry_run: bool = False,
          copied: Callable[[str], None] = lambda _: None):  # noqa: ANN202
    """move_files takes the NAS root and the worker root, in that order; this maps the source and destination onto them."""
    if direction == TO_NAS:
        nas_root, worker_root = destination_root, source_root
    else:
        nas_root, worker_root = source_root, destination_root
    return move_files(worker, direction, nas_root, worker_root, relatives, nas=LOCAL_FILES, dry_run=dry_run, copied=copied)


def _remove_quietly(files: Files, path: str) -> None:
    try:
        files.remove(path)
    except (OSError, WorkerUnreachable):
        pass  # a copy that cannot be removed now is left behind; the batch no longer points at it


def to_nas_moves(batch: Batch, new_input: str, new_output_root: str) -> tuple[list[Move], list[Move]]:
    """The moves for a normal batch becoming a worker batch: (the database rewrite, the output bases)."""
    outputs = [(batch.output_root, new_output_root)]
    return [(batch.input_folder, new_input), *outputs], outputs


def to_worker_moves(batch: Batch, new_input: str, new_output_root: str, final_root: str | None) -> tuple[list[Move], list[Move]]:
    """The moves for a worker batch becoming a normal batch on a worker: (the database rewrite, the output bases). A worker batch's
    finished videos sit in the NAS final folder, or under its output root once they were moved there."""
    outputs = [(batch.output_root, new_output_root)]
    db_moves = [(batch.input_folder, new_input), *outputs]
    if final_root:
        final_move = (final_batch_dir(final_root, batch.id), posixpath.join(new_output_root, folder_name(batch)))
        outputs.append(final_move)
        db_moves.append(final_move)
    return db_moves, outputs
