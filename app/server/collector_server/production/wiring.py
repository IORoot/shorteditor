from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import APIRouter

from collector_server.shared.database import Database
from collector_server.shared.pipeline import PipelineSource
from collector_server.shared.templates import TemplateLibrary

from .ai_preview import VideoFolderAllowance, preview_roots
from .ai_test_run import AiTestRunner
from .api import build_router
from .builtin import build_registry
from .catalog import StageLibrary
from .export_repository import ExportRepository
from .cleanup import StoredCleanups
from .final_copy import final_root_for
from .postiz_client import PostizClient
from .proxy_cache import ProxyCache
from .picture_cache import PictureCache
from .pipeline_usage import ProductionUsage
from .queue import JobQueue
from .repositories import BatchRepository, LogRepository, PassRepository
from .runner import PassRunner
from .schema import ensure_schema
from .stage_api import DEFAULT_AI_MODEL
from .service import ProductionService
from .watch_repository import WatchRepository
from .batch_watch import BatchWatcher
from .watch_conversion import convert_watches
from .process_on_worker import smallest_reservation
from .worker_api import build_worker_router
from .worker_check import WorkerChecker
from .worker_store import StoredWorkers, WorkerRecord, WorkerStore
from collector_server.shared.worker import CHECK_OK, LocalWorker, SshWorker, Worker


@dataclass
class Production:
    router: APIRouter
    queue: JobQueue
    batch_watcher: BatchWatcher | None = None
    prepare: Callable[[], None] = lambda: None  # brings the database up to date for production; run at start-up and after an import
    posted_count: Callable[[], int] = lambda: 0  # how many posted videos the app remembers
    forget_posted: Callable[[], int] = lambda: 0  # forgets them all; refused while a card runs

    def tick(self) -> None:
        """Check the watches and start whatever can start."""
        self.tick_watches()
        self.tick_queue()

    def tick_queue(self) -> None:
        self._guarded(self.queue)

    def tick_watches(self) -> None:
        """Scanning folders can be slow on a network drive, so the server runs this on its own thread."""
        self._guarded(self.batch_watcher)

    @staticmethod
    def _guarded(part) -> None:  # noqa: ANN001
        """One failing part must not stop production for good."""
        if part is None:
            return
        try:
            part.tick()
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("production tick failed")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def build_library() -> StageLibrary:
    """The stages production can run. Built first, because Pipeline checks its steps against it."""
    return StageLibrary(build_registry())


def build_usage(db: Database) -> ProductionUsage:
    """What production uses from pipelines. Needs only the database, so it can be made before production itself."""
    return ProductionUsage(BatchRepository(db), PassRepository(db))


def build_worker_for(store: WorkerStore, known_hosts: str | None, ssh_key: Callable[[str], str | None] = lambda worker_id: None, trust_new_host_keys: bool = False) -> Callable[[WorkerRecord], Worker]:
    """The worker a stored record stands for. An SSH worker reads its own key (or the shared one) on each use, and records what each connection found.
    Only the Test connection check trusts a host key it has not seen before."""

    def build(record: WorkerRecord) -> Worker:
        if record.kind == "local":
            return LocalWorker(record.id)
        return SshWorker(record.id, addresses=record.addresses, user=record.ssh_user, port=record.port, ffmpeg_path=record.ffmpeg_path, ffprobe_path=record.ffprobe_path,
                         key_text=lambda: ssh_key(record.id), known_hosts=known_hosts, work_folder=record.work_folder, trust_new_host_key=trust_new_host_keys,
                         on_connected=lambda address: store.record_result(record.id, CHECK_OK, address=address),
                         on_unreachable=lambda reason: store.record_result(record.id, reason))

    return build


def build_production(db: Database, default_output_root: str, library: StageLibrary, pipelines: PipelineSource, pictures: PictureCache, proxies: ProxyCache | None = None, ai_key: Callable[[], str | None] = lambda: None,
                     ai_model: Callable[[], str] = lambda: DEFAULT_AI_MODEL,
                     postiz: Callable[[], PostizClient | None] = lambda: None, data_dir: str | None = None, ssh_key: Callable[[str], str | None] = lambda worker_id: None,
                     browse_root: Callable[[], str] = lambda: "", templates: TemplateLibrary | None = None) -> Production:
    """Everything production needs, connected. The workers come from the Workers store, so edits apply without a restart."""
    ensure_schema(db)
    final_root = final_root_for(data_dir or os.path.dirname(os.path.abspath(default_output_root)))  # the NAS data folder
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    exports = ExportRepository(db, _now)
    cleanups = StoredCleanups(db)
    store = WorkerStore(db, now=_now)
    known_hosts = os.path.join(data_dir, "ssh_known_hosts") if data_dir else None
    checker = WorkerChecker(store, build_worker_for(store, known_hosts=known_hosts, ssh_key=ssh_key, trust_new_host_keys=True), has_key=lambda worker_id: ssh_key(worker_id) is not None,
                            room_needed=lambda worker_id: smallest_reservation(passes, batches, worker_id, pipelines))
    workers = StoredWorkers(store, build=build_worker_for(store, known_hosts=known_hosts, ssh_key=ssh_key), checker=checker)
    queue = JobQueue(passes, batches, PassRunner(batches, passes, logs, library.registry, pipelines, _now, ai_key, ai_model, postiz, exports, final_root=final_root, cleanups=cleanups, proxies=proxies, templates=templates), workers, _now, cleanups=cleanups, pipelines=pipelines)
    service = ProductionService(batches, passes, logs, library, pipelines, _now, default_output_root, exports=exports, postiz=postiz, pictures=pictures, workers=workers, proxies=proxies, final_root=final_root)
    def prepare() -> None:
        ensure_schema(db)
        converted = convert_watches(WatchRepository(db), service, batches)  # separate watches from before batches could watch become watching batches
        if converted:
            logging.getLogger(__name__).info("converted %s watches into watching batches", converted)

    prepare()
    watcher = BatchWatcher(service, batches, passes, time.time)
    allowance = VideoFolderAllowance()  # the folders the picker has chosen a video from; shared by the picker route and the preview route
    router = build_router(service, watcher.check, AiTestRunner(ai_key, proxies), video_roots=lambda: preview_roots(batches.list(), browse_root()), allowance=allowance)
    router.include_router(build_worker_router(store, checker, service.worker_removed))
    return Production(router, queue, watcher, prepare, posted_count=service.posted_count, forget_posted=service.forget_posted)
