from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple, Protocol

from collector_server.shared.worker import FALLBACK, Worker, WorkerUnreachable
from collector_server.shared.worker_files import LOCAL_FILES, Files, RemoteFiles
from .cleanup import CleanupLedger, MemoryCleanups, remove_or_owe, settle_owed
from .models import Pass
from .output_paths import output_paths
from .process_on_worker import SCRATCH_ROOT, abandon_split, draws_overlay, input_bytes, is_process_on_worker, reserved_bytes, scratch_paths, split_still_needs_copies, steps_for_reservation
from .repositories import BatchRepository, PassRepository
from .worker_store import ANY, LOCAL_ID, FixedWorkers, WorkerRoster

RECHECK_SECONDS = 60  # while a card waits for a worker that is away, that worker is checked this often
NO_SPACE = "Not enough space on worker: the card starts when the worker has room for it"
NO_WORKER_LEFT = "Needs a new worker: the worker this batch was set to run on has been removed. Choose a worker under Run on, then run the card again"
STARTED_GONE = "The worker this card started on has been removed. Run the whole card again, or for a part, run the first card of the split again"


class _Runner(Protocol):
    def run(self, pass_id: int, worker: Worker) -> None: ...


@dataclass(frozen=True)
class _Job:
    """A card that is running: the worker it runs on, its thread, whether it is a process-on-worker card, and the split it belongs to
    (its own id when it is not a part)."""

    worker_id: str
    thread: threading.Thread
    on_worker: bool
    split_id: int


class _Reservation(NamedTuple):
    """Disk space a split holds on its worker: the first card's, kept until the split's last card ends or the split is abandoned."""

    worker_id: str
    reserved_bytes: int
    batch_id: int
    work_folder: str  # the worker's when the card was started


class _Pick(NamedTuple):
    """The worker a waiting card can start on, or None. short_of_room says a free worker had too little space for the card."""

    worker_id: str | None
    short_of_room: bool


def _seconds_between(earlier: str, later: str) -> float:
    return (datetime.fromisoformat(later) - datetime.fromisoformat(earlier)).total_seconds()


class JobQueue:
    """Starts waiting passes in the order they were queued. A worker runs one normal card at a time, and nothing else
    while it runs; process-on-worker cards share a worker, up to its concurrency limit. A card whose worker is away
    waits for it, and the worker is checked every RECHECK_SECONDS while a card waits."""

    def __init__(self, passes: PassRepository, batches: BatchRepository, runner: _Runner, workers: WorkerRoster | dict[str, Worker], now: Callable[[], str], cleanups: CleanupLedger | None = None,
                 scratch_root: str = SCRATCH_ROOT, pipelines=None) -> None:  # noqa: ANN001 - PipelineSource, for overlay reservation
        self._cleanups: CleanupLedger = cleanups if cleanups is not None else MemoryCleanups()  # folders to remove once their worker answers
        self._passes, self._batches, self._runner, self._now = passes, batches, runner, now
        self._pipelines = pipelines
        self._workers: WorkerRoster = FixedWorkers(workers) if isinstance(workers, dict) else workers
        self._scratch_root = scratch_root  # where a process_on_worker card's copies go on a worker with no work folder of its own
        self._lock = threading.Lock()
        self._busy: dict[int, _Job] = {}  # pass id -> the card that is running
        # Held in memory only: a restart starts with none, and the worker's copies are removed by recover() and the owed cleanups.
        self._reserved: dict[int, _Reservation] = {}  # first card's pass id -> the worker and the bytes reserved there while its split needs them
        self._input_bytes: dict[int, int] = {}  # pass id -> the size of its clips on the NAS, read once while the card waits
        # Fallback order only: worker id -> when the queue last checked it, and whether it passed. Kept apart from the stored result,
        # which any later connection overwrites with "ok".
        self._verdicts: dict[str, tuple[str, bool]] = {}

    def tick(self) -> list[int]:
        """Start whatever can start now. Returns the ids of the passes started."""
        started: list[int] = []
        with self._lock:
            self._abandon_splits()
            self._forget_finished()
            self._recheck_away_workers()
            self._settle_owed_cleanups()
            queued = self._passes.queued()
            queued_ids = {waiting.id for waiting in queued}
            self._input_bytes = {pass_id: size for pass_id, size in self._input_bytes.items() if pass_id in queued_ids}
            for waiting in queued:
                if waiting.id in self._busy:
                    continue
                batch = self._batches.get(waiting.batch_id)
                if is_process_on_worker(batch) and self._held_behind_split(waiting):
                    continue
                run_on = batch.run_on
                pinned = self._pinned(waiting, batch)
                falling_back = run_on == FALLBACK and pinned is None  # the worker is chosen now, as the card starts
                candidates = self._workers.candidates(pinned or run_on)
                if not candidates and run_on != ANY:
                    reason = STARTED_GONE if pinned else NO_WORKER_LEFT
                    self._passes.update(waiting.id, only_if_status="queued", status="blocked", blocked_reason=reason, blocked_choices=[], blocked_items=[])
                    continue
                pick = self._fallback_worker(waiting, batch) if falling_back else self._free_worker(candidates, waiting, batch)
                if pick.worker_id is None:
                    self._wait_for(waiting, None if falling_back else candidates)
                    self._say_no_space(waiting, short=pick.short_of_room)
                    continue
                on_worker = self._copies_to(batch, pick.worker_id)
                need = self._need(waiting, batch) if on_worker else None  # None for a normal card: its files are there already
                self._wait_for(waiting, None)
                self._say_no_space(waiting, short=False)
                held = self._reserved.get(waiting.id)
                if held is not None and held.worker_id != pick.worker_id:  # a split run again elsewhere: the old worker's copies go
                    self._release(waiting.id, self._reserved.pop(waiting.id))
                if need is not None:  # a split's first card reserves its copies; its parts use them and reserve nothing more
                    self._reserved[waiting.id] = _Reservation(pick.worker_id, need, batch.id, self._work_folder(pick.worker_id))
                thread = threading.Thread(target=self._run, args=(waiting.id, self._workers.worker(pick.worker_id)), daemon=True)
                split_id = waiting.split_of if waiting.split_of is not None else waiting.id
                self._busy[waiting.id] = _Job(pick.worker_id, thread, on_worker=on_worker, split_id=split_id)
                thread.start()
                started.append(waiting.id)
        return started

    def wait_idle(self, timeout: float = 30) -> None:
        with self._lock:
            threads = [job.thread for job in self._busy.values()]
        for thread in threads:
            thread.join(timeout)

    def recover(self) -> int:
        """After a restart nothing can still be running, so passes left Running are failed."""
        stale = self._passes.running()
        for running in stale:
            self._passes.update(running.id, only_if_status="running", status="failed", error="Interrupted by a restart", finished_at=self._now())
            batch = self._batches.get(running.batch_id)
            process = batch is not None and is_process_on_worker(batch)
            ran_on = (running.worker_id or None) if process else None  # Run on may have been switched since it started
            if batch is not None and self._copies_to(batch, ran_on):  # its copies are in its scratch folder on the worker; the NAS folders are left alone
                work_folder = running.work_folder or self._scratch_root  # where it started, whatever Settings says now
                root, card_folder = scratch_paths(batch, running.id, work_folder)
                split_root = scratch_paths(batch, running.split_of if running.split_of is not None else running.id, work_folder)[1]  # a split's clips are the first card's
                disk = self._disk_of(ran_on or batch.run_on)
                if disk != LOCAL_ID:  # a scratch folder is only ever on its worker; a worker no longer set up is never cleaned on this computer
                    for folder in dict.fromkeys((card_folder, split_root)):
                        remove_or_owe(self._cleanups, disk, root, folder, self._files_on(disk), batch.id)
            elif batch is not None:  # the dead run's half-made files, on the disk the batch uses
                output_dir, work_dir = output_paths(batch, running.id, running.number)
                disk = LOCAL_ID if process else self._disk_of(batch.run_on)  # a process_on_worker batch's folders are on the NAS
                for folder in (work_dir, output_dir):  # a worker that is away is owed the cleanup, done when it answers
                    remove_or_owe(self._cleanups, disk, batch.output_root, folder, self._files_on(disk), batch.id)
        return len(stale)

    def _disk_of(self, run_on: str) -> str:
        """The name of the disk a batch's files are on: its worker's when it is tied to one, otherwise this computer's."""
        return LOCAL_ID if run_on in (ANY, LOCAL_ID) or not self._workers.has(run_on) else run_on

    def _files_on(self, disk: str) -> Files:
        return LOCAL_FILES if disk == LOCAL_ID else RemoteFiles(self._workers.worker(disk))

    def _settle_owed_cleanups(self) -> None:
        """Removes what an earlier run could not, on each disk that is answering and has no card running on it."""
        for disk in self._cleanups.disks():
            if disk != LOCAL_ID and (self._jobs_on(disk) or not self._workers.has(disk) or not self._workers.available(disk)):
                continue
            settle_owed(self._cleanups, disk, self._files_on(disk))

    def _need(self, waiting: Pass, batch: Batch) -> int | None:
        """The bytes a process-on-worker card reserves on its worker, or None for a normal card, or for a part card, whose split
        already holds its clips. The NAS folder is read once per card while it waits, not on every tick."""
        if not is_process_on_worker(batch) or waiting.split_of is not None:
            return None
        if waiting.id not in self._input_bytes:
            self._input_bytes[waiting.id] = input_bytes(waiting.folder or batch.input_folder)
        overlay = draws_overlay(steps_for_reservation(waiting, batch, self._pipelines), waiting.overrides)
        return reserved_bytes(self._input_bytes[waiting.id], overlay=overlay)

    @staticmethod
    def _copies_to(batch: Batch, worker_id: str | None) -> bool:
        """Whether a card of this batch on this worker is copied to it. A card on This computer is not: the batch's folders are already there."""
        return is_process_on_worker(batch) and worker_id != LOCAL_ID

    @staticmethod
    def _pinned(waiting: Pass, batch: Batch) -> str | None:
        """The worker a process-on-worker or Fallback order card has to go back to, whatever Run on says now: a part's clips, or the
        results of a resumed card's earlier stages, are there."""
        if not (is_process_on_worker(batch) or batch.run_on == FALLBACK) or not (waiting.split_of is not None or waiting.resume_at):
            return None
        return waiting.worker_id or None

    def _fallback_worker(self, waiting: Pass, batch: Batch) -> _Pick:
        """The first worker in the fallback order that is there and passes its check, else This computer. A busy worker is waited for."""
        for worker_id in self._workers.candidates(FALLBACK):
            if worker_id == LOCAL_ID:
                return _Pick(LOCAL_ID if self._slot_free(LOCAL_ID, on_worker=False) else None, False)
            if self._jobs_on(worker_id):  # no new check while it works: its own cards may be using the room a check asks for
                checked = self._verdicts.get(worker_id)
                if not self._workers.available(worker_id) or (checked is not None and not checked[1]):
                    continue
                if not self._slot_free(worker_id, on_worker=True):
                    return _Pick(None, False)
            elif not self._passes_check(worker_id):
                continue
            need = self._need(waiting, batch)
            try:
                room = need is None or self._room_on(worker_id, need, exclude=waiting.id)
            except (WorkerUnreachable, OSError):
                continue
            if room:
                return _Pick(worker_id, False)
            if any(item.worker_id == worker_id for pass_id, item in self._reserved.items() if pass_id != waiting.id):
                return _Pick(None, True)  # other cards hold the room: it is busy, not unusable
        return _Pick(None, False)

    def _passes_check(self, worker_id: str) -> bool:
        """Checks the worker, at most once every RECHECK_SECONDS. A connection lost since the check also counts against it."""
        now = self._now()
        checked = self._verdicts.get(worker_id)
        if checked is not None and _seconds_between(checked[0], now) < RECHECK_SECONDS:
            return checked[1] and self._workers.available(worker_id)
        result = self._workers.check(worker_id)
        passed = self._workers.available(worker_id) if result is None else result
        self._verdicts[worker_id] = (now, passed)
        return passed

    def _free_worker(self, candidates: list[str], waiting: Pass, batch: Batch) -> _Pick:
        """The first candidate that has a free slot for this card, is there, and has room for the card's reservation (any room
        for a normal card). The folder is only read once a slot is free. Also says whether a free candidate was short of room."""
        short = False
        for worker_id in candidates:
            on_worker = self._copies_to(batch, worker_id)
            if not self._slot_free(worker_id, on_worker=on_worker) or not self._workers.available(worker_id):
                continue
            need = self._need(waiting, batch) if on_worker else None
            try:
                room = need is None or self._room_on(worker_id, need, exclude=waiting.id)
            except (WorkerUnreachable, OSError):
                continue  # not answering now: it is not a candidate this time
            if room:
                return _Pick(worker_id, False)
            short = True
        return _Pick(None, short)

    def _jobs_on(self, worker_id: str) -> list[_Job]:
        return [job for job in self._busy.values() if job.worker_id == worker_id]

    def _slot_free(self, worker_id: str, on_worker: bool) -> bool:
        """A normal card needs its worker to itself. A process-on-worker card needs fewer cards running there than the
        worker's limit, and no normal card running there."""
        jobs = self._jobs_on(worker_id)
        if not jobs:
            return True
        if not on_worker or any(not job.on_worker for job in jobs):
            return False
        return len(jobs) < self._workers.limit(worker_id)

    def _room_on(self, worker_id: str, need: int, exclude: int) -> bool:
        """Free space on the worker's disk, less what splits have reserved there, covers `need`. A card's own earlier reservation is not counted against it."""
        free = self._files_on(worker_id).free(self._work_folder(worker_id))
        reserved = sum(item.reserved_bytes for pass_id, item in self._reserved.items() if item.worker_id == worker_id and pass_id != exclude)
        return free - reserved >= need

    def _work_folder(self, worker_id: str) -> str:
        """The folder a card started on this worker now would use."""
        return getattr(self._workers.worker(worker_id), "work_folder", None) or self._scratch_root

    def _held_behind_split(self, waiting: Pass) -> bool:
        """A card of a split waits while another card of its split runs. A part also waits while its first card is queued or running,
        so the clips it renders from are not being copied or are not in use by a run that is changing them."""
        split_id = waiting.split_of if waiting.split_of is not None else waiting.id
        if any(job.split_id == split_id for job in self._busy.values()):
            return True
        if waiting.split_of is not None:
            first = self._passes.get(waiting.split_of)
            return first is not None and first.status in ("queued", "running")
        return False

    def _abandon_splits(self) -> None:
        """A part that failed or was stopped abandons its split: the parts that have not started are failed, so they never run without their clips."""
        now = self._now()
        for waiting in self._passes.queued():
            batch = self._batches.get(waiting.batch_id)
            if waiting.split_of is not None and batch is not None and is_process_on_worker(batch):
                abandon_split(self._passes, waiting.split_of, now)

    def _release(self, first_id: int, reservation: _Reservation) -> None:
        """Releases a split's reservation and removes the clips its worker folder held. A worker that cannot be reached is owed the removal."""
        batch = self._batches.get(reservation.batch_id)
        if batch is None or not self._workers.has(reservation.worker_id):
            return
        first = self._passes.get(first_id)
        root, folder = scratch_paths(batch, first_id, (first.work_folder if first is not None else "") or reservation.work_folder)
        remove_or_owe(self._cleanups, reservation.worker_id, root, folder, RemoteFiles(self._workers.worker(reservation.worker_id)), reservation.batch_id)

    def _say_no_space(self, waiting: Pass, *, short: bool) -> None:
        reason = NO_SPACE if short else None
        if waiting.waiting_reason != reason:
            self._passes.update(waiting.id, only_if_status="queued", waiting_reason=reason)

    def _wait_for(self, waiting: Pass, candidates: list[str] | None) -> None:
        """Records the worker a card waits for: the first of its candidates that is away, when none of them is there.
        None (the card can start, or it waits only behind busy workers) clears it."""
        away = None
        if candidates and not any(self._workers.available(worker_id) for worker_id in candidates):
            away = candidates[0]
        if waiting.waiting_worker != away:
            self._passes.update(waiting.id, only_if_status="queued", waiting_worker=away)

    def _recheck_away_workers(self) -> None:
        """Checks each away worker that a card waits for, once every RECHECK_SECONDS. Nothing is checked while nothing waits."""
        now = self._now()
        waited_for = {waiting.waiting_worker for waiting in self._passes.queued() if waiting.waiting_worker} | set(self._cleanups.disks())
        for worker_id in sorted(waited_for):
            if self._jobs_on(worker_id) or not self._workers.has(worker_id) or self._workers.available(worker_id):
                continue
            last = self._workers.checked_at(worker_id)
            if last is None or _seconds_between(last, now) >= RECHECK_SECONDS:
                self._workers.check(worker_id)

    def _forget_finished(self) -> None:
        self._busy = {pass_id: job for pass_id, job in self._busy.items() if job.thread.is_alive()}
        now = self._now()
        for first_id, reservation in list(self._reserved.items()):  # a split's space is released when no card of it runs or is still to run
            if first_id in self._busy or split_still_needs_copies(self._passes, first_id, now):
                continue
            self._reserved.pop(first_id)
            self._release(first_id, reservation)

    def _run(self, pass_id: int, worker: Worker) -> None:
        try:
            self._runner.run(pass_id, worker)
        except Exception as error:  # noqa: BLE001 - the runner reports its own failures; this is the last resort
            self._passes.update(pass_id, only_if_status="running", status="failed", error=f"Something went wrong: {type(error).__name__}", finished_at=self._now())
