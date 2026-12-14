from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from collector_server.shared.worker import Worker, WorkerUnreachable
from collector_server.shared.worker_files import LOCAL_FILES, Files, RemoteFiles
from .models import Pass
from .output_paths import output_paths, remove_inside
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

    def __init__(self, passes: PassRepository, batches: BatchRepository, runner: _Runner, workers: WorkerRoster | dict[str, Worker], now: Callable[[], str]) -> None:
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
            if batch is not None:  # the dead run's half-made files, on the disk the batch uses
                output_dir, work_dir = output_paths(batch, running.id, running.number)
                disk = self._files_for(batch)
                with contextlib.suppress(OSError, WorkerUnreachable):  # a worker that is away keeps them until the card is run again
                    remove_inside(batch.output_root, work_dir, disk)
                    remove_inside(batch.output_root, output_dir, disk)
        return len(stale)

    def _files_for(self, batch) -> Files:  # noqa: ANN001 - a Batch
        """The disk the batch's files are on: its worker's when it is tied to one, otherwise this computer's."""
        if batch.run_on in (ANY, LOCAL_ID) or not self._workers.has(batch.run_on):
            return LOCAL_FILES
        return RemoteFiles(self._workers.worker(batch.run_on))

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
        waited_for = {waiting.waiting_worker for waiting in self._passes.queued() if waiting.waiting_worker}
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
