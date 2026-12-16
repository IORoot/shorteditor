from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import TypeVar

from ..shared.worker import FALLBACK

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


def is_fallback(collector: CollectorRecord) -> bool:
    return collector.source_type == "worker" and collector.worker_id == FALLBACK


def resolve_fallback(collector: CollectorRecord, first_worker: Callable[[], str | None]) -> CollectorRecord:
    """A Fallback order collector as it runs now: on the worker first_worker finds, else on this computer, at the same paths."""
    if not is_fallback(collector):
        return collector
    worker_id = first_worker()
    return replace(collector, worker_id=worker_id) if worker_id else replace(collector, source_type="local", worker_id="")
