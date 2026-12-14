from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from .domain import CollectorRecord

T = TypeVar("T")


def by_source(collector: CollectorRecord, local: T, worker_for: Callable[[str], T] | None) -> T:
    """The one place that picks between this computer and a worker, by where the collector's source is.

    worker_for gives the worker's version by its id in Settings; without it a worker source can't be used.
    """
    if collector.source_type != "worker":
        return local
    if worker_for is None:
        raise ValueError("Worker sources can't be used here")
    return worker_for(collector.worker_id)
