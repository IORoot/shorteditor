from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .collection.api import build_router
from .collection.browser import FolderBrowser
from .shared.clock import SystemClock
from .shared.ui import mount_ui
from .collection.collector_repository import CollectorRepository
from .collection.domain import CollectorRecord
from .collection.source_choice import resolve_fallback
from .shared.database import Database
from .shared.start_up_backup import back_up_database
from .collection.executor import TransferExecutor
from .collection.file_transfer import FileTransfer
from .collection.local_mover import LocalMover
from .collection.move_repository import MoveRepository
from .collection.planner import TransferPlanner
from .collection.run_repository import RunRepository
from .collection.run_service import RunService
from .collection.scheduler import Scheduler
from .collection.source_probe import PlannerProbe
from .collection.seed import seed_demo
from .collection.ssh_migration import migrate_ssh_collectors
from .collection.service import CollectorService
from .collection.worker_browser import WorkerFolderBrowser
from .collection.worker_transfer import WorkerTransfer
from .collection.source_checker import SourceReachability
from .collection.undo import UndoService
from .pipeline.wiring import build_pipeline
from .settings.app_settings import OPENROUTER_KEY, OPENROUTER_MODEL, AppSettings, build_settings_router
from .settings.backup import build_backup_router
from .settings.version import DEV_IMAGE_SHA, IMAGE_SHA_ENV, build_version_router
from .settings.ssh_key import SshKeySources, build_ssh_key_router
from .production.repositories import PassRepository
from .production.postiz_client import PostizClient
from .production.stage_api import DEFAULT_AI_MODEL
from .settings.postiz_settings import POSTIZ_KEY, active_url, build_postiz_router
from .production.wiring import build_library, build_production, build_usage, build_worker_for
from .templates.api import build_router as build_templates_router
from .templates.schema import ensure_schema as ensure_templates_schema
from .templates.service import TemplateService
from .templates.store import TemplateStore
from .production.picture_cache import PictureCache
from .production.proxy_cache import ProxyCache
from .production.worker_check import WorkerChecker
from .production.worker_store import WorkerStore
from .shared.errors import NotFoundError
from .shared.worker import CHECK_OK, FALLBACK, Worker

TICK_SECONDS = 30
PRODUCTION_TICK_SECONDS = 2
DB_ENV = "SHORT_EDITOR_DB"
OUTPUT_ENV = "SHORT_EDITOR_OUTPUT"
SEED_DEMO_ENV = "SHORT_EDITOR_SEED_DEMO"  # on unless set to an off value; the container sets it off
CACHE_ENV = "SHORT_EDITOR_CACHE"
BACKUPS_ENV = "SHORT_EDITOR_BACKUPS"
UI_ENV = "SHORT_EDITOR_UI"  # the built web app's folder; set in the image, unset in development where Vite serves the UI
UI_ORIGIN_ENV = "SHORT_EDITOR_UI_ORIGIN"  # where the hidden browser loads the template render page
_OFF_VALUES = {"0", "false", "no", "off"}


def create_default_app() -> FastAPI:
    db_path = os.environ.get(DB_ENV, "short_editor.db")
    data_dir = os.path.dirname(os.path.abspath(db_path))
    cache_dir = os.environ.get(CACHE_ENV) or os.path.join(data_dir, "cache")
    backups_dir = os.environ.get(BACKUPS_ENV) or os.path.join(data_dir, "backups")
    seed_demo_on = os.environ.get(SEED_DEMO_ENV, "1").strip().lower() not in _OFF_VALUES
    clock = SystemClock()
    back_up_database(db_path, backups_dir, now=clock.now(), image_sha=os.environ.get(IMAGE_SHA_ENV) or DEV_IMAGE_SHA)  # before the database is opened
    db = Database(db_path)
    collectors = CollectorRepository(db)
    runs = RunRepository(db)
    moves = MoveRepository(db)
    files = FileTransfer()
    worker_store = WorkerStore(db)
    app_settings = AppSettings(db)
    ssh_keys = SshKeySources(app_settings, data_dir)
    build_worker = build_worker_for(worker_store, known_hosts=os.path.join(data_dir, "ssh_known_hosts"), ssh_key=ssh_keys.active_text)

    def worker_for(worker_id: str) -> Worker:
        try:
            return build_worker(worker_store.get(worker_id))
        except NotFoundError as error:
            raise ValueError("That worker is not in Settings") from error

    checker = WorkerChecker(worker_store, build_worker_for(worker_store, known_hosts=os.path.join(data_dir, "ssh_known_hosts"), ssh_key=ssh_keys.active_text, trust_new_host_keys=True),
                            has_key=lambda worker_id: ssh_keys.active_text(worker_id) is not None)

    def first_passing_worker() -> str | None:
        return next((record.id for record in worker_store.list() if record.kind == "ssh" and checker.check(record.id).result == CHECK_OK), None)

    def resolve(collector: CollectorRecord) -> CollectorRecord:
        return resolve_fallback(collector, first_passing_worker)

    planner = TransferPlanner(clock, worker_for, resolve)
    mover = LocalMover(planner, TransferExecutor(files, moves), lambda worker_id: TransferExecutor(WorkerTransfer(worker_for(worker_id)), moves))
    scheduler = Scheduler(
        collectors, runs, SourceReachability(worker_for), mover, clock, undoable=lambda run_id: moves.count(run_id) > 0, probe=PlannerProbe(planner), resolve=resolve
    )

    def worker_name(worker_id: str) -> str:
        if worker_id == FALLBACK:
            return "Fallback order"
        try:
            return worker_store.get(worker_id).name
        except NotFoundError:
            return worker_id

    def worker_exists(worker_id: str) -> bool:
        return worker_id == FALLBACK or any(record.id == worker_id for record in worker_store.list())

    service = CollectorService(collectors, runs, clock, scheduler.watch_info, worker_exists=worker_exists, worker_label=worker_name, planner=planner)
    run_service = RunService(collectors, planner, scheduler, UndoService(moves, runs, files, collectors, lambda worker_id: WorkerTransfer(worker_for(worker_id))))
    if seed_demo_on:
        seed_demo(collectors, service.save_schedule)
    output_root = os.environ.get(OUTPUT_ENV) or os.path.join(data_dir, "production_output")
    library = build_library()
    pipeline = build_pipeline(db, library, build_usage(db))  # Pipeline reads production's usage and stage library

    def postiz_client() -> PostizClient | None:
        url, key = active_url(app_settings), app_settings.get(POSTIZ_KEY)
        return PostizClient(url, key) if url and key else None  # read when a card starts, so a saved change applies to the next card

    pictures = PictureCache(cache_dir)
    ensure_templates_schema(db)
    ui_origin = os.environ.get(UI_ORIGIN_ENV) or ("http://127.0.0.1:8000" if os.environ.get(UI_ENV) else "http://127.0.0.1:5173")
    templates = TemplateService(TemplateStore(db), ui_origin=ui_origin)
    production = build_production(db, output_root, library, pipeline.service, pictures, proxies=ProxyCache(os.path.join(cache_dir, "proxies")), ai_key=lambda: app_settings.get(OPENROUTER_KEY), ai_model=lambda: app_settings.get(OPENROUTER_MODEL) or DEFAULT_AI_MODEL, postiz=postiz_client, data_dir=data_dir, ssh_key=ssh_keys.active_text, browse_root=FolderBrowser().root, templates=templates)

    migrate_ssh_collectors(db, worker_store)  # the workers table exists now that production is built

    def reload_state() -> None:
        """What start-up sets up, run again after an import replaces the database."""
        db.prepare()
        production.prepare()
        ensure_templates_schema(db)
        migrate_ssh_collectors(db, worker_store)
        scheduler.forget_watches()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        production.queue.recover()  # nothing can still be running now; one server process only
        async def loop() -> None:
            while True:
                await asyncio.to_thread(scheduler.tick)
                await asyncio.sleep(TICK_SECONDS)

        async def production_loop(tick) -> None:  # noqa: ANN001
            while True:
                await asyncio.to_thread(tick)
                await asyncio.sleep(PRODUCTION_TICK_SECONDS)

        tasks = [
            asyncio.create_task(loop()),
            asyncio.create_task(production_loop(production.tick_queue)),
            asyncio.create_task(production_loop(production.tick_watches)),  # its own thread: a slow scan must not delay the queue
        ]
        yield
        for task in tasks:
            task.cancel()

    app = FastAPI(title="Short Editor", lifespan=lifespan)
    build_worker = build_worker_for(worker_store, known_hosts=os.path.join(data_dir, "ssh_known_hosts"), ssh_key=ssh_keys.active_text)  # the same connection the production queue uses
    app.include_router(build_router(service, FolderBrowser(), run_service, WorkerFolderBrowser(lambda worker_id: build_worker(worker_store.get(worker_id)))))
    app.include_router(pipeline.router)
    app.include_router(production.router)
    app.include_router(build_templates_router(templates))
    app.include_router(build_settings_router(app_settings))
    app.include_router(build_version_router())
    app.include_router(build_postiz_router(app_settings, posted_count=production.posted_count, forget_posted=production.forget_posted))
    app.include_router(build_ssh_key_router(ssh_keys, ssh_worker_ids=lambda: [w.id for w in worker_store.list() if w.kind == "ssh"]))
    app.include_router(build_backup_router(db, app_settings, backups_dir=backups_dir, now=clock.now, has_running_card=lambda: bool(PassRepository(db).running()), reload=reload_state))
    ui_folder = os.environ.get(UI_ENV)
    if ui_folder:
        mount_ui(app, ui_folder)  # last, so API routes always win
    return app


app = create_default_app()
