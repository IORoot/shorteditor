from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Path, Response
from pydantic import Field

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.errors import guarded

from .worker_check import WorkerCheck, WorkerChecker
from .worker_store import WorkerRecord, WorkerSettings, WorkerStore

WorkerId = Annotated[str, Path(min_length=1, max_length=80)]


class WorkerOrder(CamelModel):
    ids: list[str] = Field(max_length=50)  # every SSH worker in order; This computer may follow them


def build_worker_router(store: WorkerStore, checker: WorkerChecker, on_removed: Callable[[str, str], None] = lambda worker_id, name: None) -> APIRouter:
    """The Workers API. Paths start at /workers; the production router adds /api/production."""
    router = APIRouter()

    @router.get("/workers", response_model=list[WorkerRecord])
    def workers() -> list[WorkerRecord]:
        return store.list()

    @router.post("/workers", response_model=WorkerRecord, status_code=201)
    def add_worker(body: WorkerSettings) -> WorkerRecord:
        return guarded(lambda: store.add(body))

    @router.get("/workers/order", response_model=WorkerOrder)
    def fallback_order() -> WorkerOrder:
        return WorkerOrder(ids=store.fallback_order())

    @router.put("/workers/order", response_model=list[WorkerRecord])  # before /workers/{worker_id}, so "order" is not read as an id
    def reorder(body: WorkerOrder) -> list[WorkerRecord]:
        return guarded(lambda: store.reorder(body.ids))

    @router.put("/workers/{worker_id}", response_model=WorkerRecord)
    def edit_worker(worker_id: WorkerId, body: WorkerSettings) -> WorkerRecord:
        return guarded(lambda: store.update(worker_id, body))

    @router.post("/workers/{worker_id}/check", response_model=WorkerCheck)  # Test connection, and Check now on a waiting card
    def check_worker(worker_id: WorkerId) -> WorkerCheck:
        return guarded(lambda: checker.check(worker_id))

    @router.delete("/workers/{worker_id}", status_code=204)
    def remove_worker(worker_id: WorkerId) -> Response:
        def remove() -> None:
            record = store.get(worker_id)
            if record.kind != "local":  # This computer is refused below, with nothing changed
                on_removed(record.id, record.name)  # before the removal, so the queue never sees a batch naming a worker that is gone
            store.remove(worker_id)

        guarded(remove)
        return Response(status_code=204)

    return router
