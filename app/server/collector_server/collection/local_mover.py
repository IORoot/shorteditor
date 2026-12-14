from __future__ import annotations

from collections.abc import Callable

from .domain import CollectorRecord
from .executor import TransferExecutor
from .planner import TransferPlanner

_PAST = {"move": "Moved", "copy": "Copied", "link": "Linked"}


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


class LocalMover:
    def __init__(self, planner: TransferPlanner, executor: TransferExecutor, worker_executor: Callable[[str], TransferExecutor] | None = None) -> None:
        """worker_executor gives the executor that transfers on a worker, by the worker's id in Settings."""
        self._planner = planner
        self._executor = executor
        self._worker_executor = worker_executor

    def move(self, collector: CollectorRecord, run_id: int, progress: Callable[[str], None]) -> str:
        plan = self._planner.plan(collector)
        if plan.total_files == 0:
            return "No new clips found"
        done = self._executor_for(collector).execute(plan, collector.transfer, run_id, progress)
        return f"{_PAST[collector.transfer]} {plural(done, 'clip')} into {plural(plan.folder_count, 'folder')}"

    def _executor_for(self, collector: CollectorRecord) -> TransferExecutor:
        """A worker collector's plan names paths on the worker, so its clips are transferred there, never on this computer's disk."""
        if collector.source_type != "worker":
            return self._executor
        if self._worker_executor is None:
            raise ValueError("Worker sources can't be moved here")
        return self._worker_executor(collector.worker_id)
