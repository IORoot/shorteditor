from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from collector_server.shared.worker import Worker
from collector_server.shared.worker_files import LOCAL_FILES, Files, RemoteFiles
from .cleanup import CleanupLedger, MemoryCleanups, remove_or_owe, settle_owed
from .models import Pass
from .output_paths import output_paths
from .process_on_worker import is_process_on_worker, scratch_paths
from .repositories import BatchRepository, PassRepository
from .worker_store import ANY, LOCAL_ID, FixedWorkers, WorkerRoster

RECHECK_SECONDS = 60  # while a card waits for a worker that is away, that worker is checked this often
NO_WORKER_LEFT = "Needs a new worker: the worker this batch was set to run on has been removed. Choose a worker under Run on, then run the card again"


class _Runner(Protocol):
    def run(self, pass_id: int, worker: Worker) -> None: ...


def _seconds_between(earlier: str, later: str) -> float:
    return (datetime.fromisoformat(later) - datetime.fromisoformat(earlier)).total_seconds()


class JobQueue:
    """Starts waiting passes in the order they were queued, one job per worker. A card whose worker is away waits
    for it, and the worker is checked every RECHECK_SECONDS while a card waits."""

    def __init__(self, passes: PassRepository, batches: BatchRepository, runner: _Runner, workers: WorkerRoster | dict[str, Worker], now: Callable[[], str], cleanups: CleanupLedger | None = None) -> None:
        self._cleanups: CleanupLedger = cleanups if cleanups is not None else MemoryCleanups()  # folders to remove once their worker answers
        self._passes, self._batches, self._runner, self._now = passes, batches, runner, now
        self._workers: WorkerRoster = FixedWorkers(workers) if isinstance(workers, dict) else workers
        self._lock = threading.Lock()
        self._busy: dict[str, tuple[int, threading.Thread]] = {}  # worker id -> (pass id, its thread)

    def tick(self) -> list[int]:
        """Start whatever can start now. Returns the ids of the passes started."""
        started: list[int] = []
        with self._lock:
            self._forget_finished()
            self._recheck_away_workers()
            self._settle_owed_cleanups()
            if len(self._busy) >= len(self._workers.ids()):
                return started  # every worker is busy, so there is nothing to look for
            active = {pass_id for pass_id, _ in self._busy.values()}
            for waiting in self._passes.queued():
                if waiting.id in active:
                    continue
                run_on = self._batches.get(waiting.batch_id).run_on
                candidates = self._workers.candidates(run_on)
                if not candidates and run_on != ANY:
                    self._passes.update(waiting.id, only_if_status="queued", status="blocked", blocked_reason=NO_WORKER_LEFT, blocked_choices=[], blocked_items=[])
                    continue
                worker_id = self._free_worker(candidates)
                if worker_id is None:
                    self._wait_for(waiting, candidates)
                    continue
                self._wait_for(waiting, None)
                thread = threading.Thread(target=self._run, args=(waiting.id, self._workers.worker(worker_id)), daemon=True)
                self._busy[worker_id] = (waiting.id, thread)
                thread.start()
                started.append(waiting.id)
        return started

    def wait_idle(self, timeout: float = 30) -> None:
        with self._lock:
            threads = [thread for _, thread in self._busy.values()]
        for thread in threads:
            thread.join(timeout)

    def recover(self) -> int:
        """After a restart nothing can still be running, so passes left Running are failed."""
        stale = self._passes.running()
        for running in stale:
            self._passes.update(running.id, only_if_status="running", status="failed", error="Interrupted by a restart", finished_at=self._now())
            batch = self._batches.get(running.batch_id)
            if batch is not None and is_process_on_worker(batch):  # its copies are in its scratch folder on the worker; the NAS folders are left alone
                root, card_folder = scratch_paths(batch, running.id)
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
            if disk != LOCAL_ID and (disk in self._busy or not self._workers.has(disk) or not self._workers.available(disk)):
                continue
            settle_owed(self._cleanups, disk, self._files_on(disk))

    def _free_worker(self, candidates: list[str]) -> str | None:
        return next((worker_id for worker_id in candidates if worker_id not in self._busy and self._workers.available(worker_id)), None)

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
            if worker_id in self._busy or not self._workers.has(worker_id) or self._workers.available(worker_id):
                continue
            last = self._workers.checked_at(worker_id)
            if last is None or _seconds_between(last, now) >= RECHECK_SECONDS:
                self._workers.check(worker_id)

    def _forget_finished(self) -> None:
        self._busy = {worker_id: item for worker_id, item in self._busy.items() if item[1].is_alive()}

    def _run(self, pass_id: int, worker: Worker) -> None:
        try:
            self._runner.run(pass_id, worker)
        except Exception as error:  # noqa: BLE001 - the runner reports its own failures; this is the last resort
            self._passes.update(pass_id, only_if_status="running", status="failed", error=f"Something went wrong: {type(error).__name__}", finished_at=self._now())
