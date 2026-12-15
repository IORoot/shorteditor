from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple, Protocol

from collector_server.shared.worker import Worker
from collector_server.shared.worker_files import LOCAL_FILES, Files, RemoteFiles
from .cleanup import CleanupLedger, MemoryCleanups, remove_or_owe, settle_owed
from .models import Pass
from .output_paths import output_paths
from .process_on_worker import SCRATCH_ROOT, input_bytes, is_process_on_worker, reserved_bytes, scratch_paths
from .repositories import BatchRepository, PassRepository
from .worker_store import ANY, LOCAL_ID, FixedWorkers, WorkerRoster

RECHECK_SECONDS = 60  # while a card waits for a worker that is away, that worker is checked this often
NO_SPACE = "Not enough space on worker: the card starts when the worker has room for it"
NO_WORKER_LEFT = "Needs a new worker: the worker this batch was set to run on has been removed. Choose a worker under Run on, then run the card again"


class _Runner(Protocol):
    def run(self, pass_id: int, worker: Worker) -> None: ...


@dataclass(frozen=True)
class _Job:
    """A card that is running: the worker it runs on, its thread, and whether it is a process-on-worker card."""

    worker_id: str
    thread: threading.Thread
    on_worker: bool


class _Reservation(NamedTuple):
    """Disk space a running process-on-worker card holds on its worker until it ends."""

    worker_id: str
    reserved_bytes: int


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
                 scratch_root: str = SCRATCH_ROOT) -> None:
        self._cleanups: CleanupLedger = cleanups if cleanups is not None else MemoryCleanups()  # folders to remove once their worker answers
        self._passes, self._batches, self._runner, self._now = passes, batches, runner, now
        self._workers: WorkerRoster = FixedWorkers(workers) if isinstance(workers, dict) else workers
        self._scratch_root = scratch_root  # the folder on a worker whose disk a process_on_worker card's copies go on
        self._lock = threading.Lock()
        self._busy: dict[int, _Job] = {}  # pass id -> the card that is running
        # Held in memory only: a restart starts with none, and the worker's copies are removed by recover() and the owed cleanups.
        self._reserved: dict[int, _Reservation] = {}  # pass id -> the worker and the bytes reserved there while the card runs
        self._input_bytes: dict[int, int] = {}  # pass id -> the size of its clips on the NAS, read once while the card waits

    def tick(self) -> list[int]:
        """Start whatever can start now. Returns the ids of the passes started."""
        started: list[int] = []
        with self._lock:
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
                run_on = batch.run_on
                candidates = self._workers.candidates(run_on)
                if not candidates and run_on != ANY:
                    self._passes.update(waiting.id, only_if_status="queued", status="blocked", blocked_reason=NO_WORKER_LEFT, blocked_choices=[], blocked_items=[])
                    continue
                pick = self._free_worker(candidates, waiting, batch)
                if pick.worker_id is None:
                    self._wait_for(waiting, candidates)
                    self._say_no_space(waiting, short=pick.short_of_room)
                    continue
                need = self._need(waiting, batch)  # None for a normal card: its files are on the worker already
                self._wait_for(waiting, None)
                self._say_no_space(waiting, short=False)
                if need is not None:
                    self._reserved[waiting.id] = _Reservation(pick.worker_id, need)
                thread = threading.Thread(target=self._run, args=(waiting.id, self._workers.worker(pick.worker_id)), daemon=True)
                self._busy[waiting.id] = _Job(pick.worker_id, thread, on_worker=need is not None)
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
            if batch is not None and is_process_on_worker(batch):  # its copies are in its scratch folder on the worker; the NAS folders are left alone
                root, card_folder = scratch_paths(batch, running.id, self._scratch_root)
                disk = self._disk_of(batch.run_on)
                if disk != LOCAL_ID:  # a scratch folder is only ever on its worker; a worker no longer set up is never cleaned on this computer
                    remove_or_owe(self._cleanups, disk, root, card_folder, self._files_on(disk))
            elif batch is not None:  # the dead run's half-made files, on the disk the batch uses
                output_dir, work_dir = output_paths(batch, running.id, running.number)
                disk = self._disk_of(batch.run_on)
                for folder in (work_dir, output_dir):  # a worker that is away is owed the cleanup, done when it answers
                    remove_or_owe(self._cleanups, disk, batch.output_root, folder, self._files_on(disk))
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
        """The bytes a process-on-worker card reserves on its worker, or None for a normal card. The NAS folder is read once
        per card while it waits, not on every tick."""
        if not is_process_on_worker(batch):
            return None
        if waiting.id not in self._input_bytes:
            self._input_bytes[waiting.id] = input_bytes(waiting.folder or batch.input_folder)
        return reserved_bytes(self._input_bytes[waiting.id])

    def _free_worker(self, candidates: list[str], waiting: Pass, batch: Batch) -> _Pick:
        """The first candidate that has a free slot for this card, is there, and has room for the card's reservation (any room
        for a normal card). The folder is only read once a slot is free. Also says whether a free candidate was short of room."""
        on_worker = is_process_on_worker(batch)
        short = False
        for worker_id in candidates:
            if not self._slot_free(worker_id, on_worker=on_worker) or not self._workers.available(worker_id):
                continue
            need = self._need(waiting, batch)
            try:
                room = need is None or self._room_on(worker_id, need)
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

    def _room_on(self, worker_id: str, need: int) -> bool:
        """Free space on the worker's disk, less what running cards have reserved there, covers `need`."""
        free = self._files_on(worker_id).free(self._scratch_root)
        reserved = sum(item.reserved_bytes for item in self._reserved.values() if item.worker_id == worker_id)
        return free - reserved >= need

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
        self._reserved = {pass_id: item for pass_id, item in self._reserved.items() if pass_id in self._busy}  # a card that has ended has released its space

    def _run(self, pass_id: int, worker: Worker) -> None:
        try:
            self._runner.run(pass_id, worker)
        except Exception as error:  # noqa: BLE001 - the runner reports its own failures; this is the last resort
            self._passes.update(pass_id, only_if_status="running", status="failed", error=f"Something went wrong: {type(error).__name__}", finished_at=self._now())
