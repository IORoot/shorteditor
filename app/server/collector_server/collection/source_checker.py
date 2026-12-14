from __future__ import annotations

import os
from collections.abc import Callable
from typing import Protocol

from ..shared.worker import Worker, WorkerUnreachable
from .domain import CollectorRecord
from .source_choice import by_source


class SourceChecker(Protocol):
    def is_reachable(self, collector: CollectorRecord) -> bool: ...


class LocalSourceChecker:
    def is_reachable(self, source: str) -> bool:
        return os.path.isdir(source)


class SourceReachability:
    """Whether a collector's source can be reached: the folder on this computer, or the worker that holds it."""

    def __init__(self, worker_for: Callable[[str], Worker] | None = None) -> None:
        """worker_for gives the worker a worker source names, by its id in Settings."""
        self._local = LocalSourceChecker()
        self._worker_for = worker_for

    def is_reachable(self, collector: CollectorRecord) -> bool:
        check = by_source(collector, self._local_reachable, lambda worker_id: lambda record: self._worker_answers(worker_id))
        return check(collector)

    def _local_reachable(self, collector: CollectorRecord) -> bool:
        return self._local.is_reachable(collector.source)

    def _worker_answers(self, worker_id: str) -> bool:
        if self._worker_for is None:
            return False
        try:
            connect = getattr(self._worker_for(worker_id), "connect", None)  # a worker on this computer has no connection to make
            if connect is not None:
                connect()
        except (WorkerUnreachable, ValueError):  # ValueError: the worker is no longer in Settings
            return False
        return True
