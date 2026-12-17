from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, TypeVar

from fastapi import APIRouter, HTTPException, Path, Query
from fastapi.responses import FileResponse, Response

from collector_server.shared.handoff import StageHandoff

from .models import VideoFolder, BatchMove, MovePlanResult, WatchCheckResult, Approval, CutEntry, CutResend, CutVersionChoice, RerunFrom, RunCard, ExportRecord, StageSettingsSave, TrimsSave, ActionRequest, ActionResults, Batch, BatchesDelete, BatchesDeleted, BatchListItem, BatchUpdate, BulkCreate, BulkResult, Defaults, FolderPreview, FolderPreviewRequest, BatchCard, BatchCreate, BatchDetail, LogEntry, LogKind, LogLines, Pass, PipelineChoice, Resolve, RunAgain, TimelineOpened
from collector_server.shared.errors import InvalidInputError, guarded
from collector_server.shared.worker import WorkerUnreachable

from .ai_preview import FolderMissing, FolderRefused, PreviewMissing, PreviewRefused, VideoFolderAllowance, preview_path
from .ai_test_run import AiTestRequest, AiTestResult, AiTestRunner
from .batch_watch import WatchCheck
from .move_files import MoveError
from .picture_cache import PLACEHOLDER, PLACEHOLDER_MEDIA_TYPE, WORKER_UNREACHABLE_PLACEHOLDER
from .service import ProductionService
from .stage_api import StageError


T = TypeVar("T")
Id = Annotated[int, Path(ge=1, le=2**63 - 1)]
StageKey = Annotated[str, Path(min_length=1, max_length=80)]


def _picture(path: str | None) -> Response:
    """The picture file, or the placeholder when the clip cannot be read. The placeholder is not cached by the browser."""
    if path is None:
        return Response(PLACEHOLDER, media_type=PLACEHOLDER_MEDIA_TYPE, headers={"Cache-Control": "no-store"})
    return FileResponse(path, media_type="image/jpeg")


def _picture_from(find: Callable[[], str | None]) -> Response:
    """The picture `find` gives. A clip on a worker that cannot be reached, with no picture kept, shows "Worker unreachable"."""
    try:
        return _picture(guarded(find))
    except WorkerUnreachable:
        return Response(WORKER_UNREACHABLE_PLACEHOLDER, media_type=PLACEHOLDER_MEDIA_TYPE, headers={"Cache-Control": "no-store"})


def _worker_checked(call: Callable[[], T]) -> T:
    """Run a service call; a worker that cannot be reached is a 503 that says so."""
    try:
        return call()
    except WorkerUnreachable as error:
        raise HTTPException(status_code=503, detail="Worker unreachable") from error


def _moving(call: Callable[[], T]) -> T:
    """Run a move call: a worker that cannot be reached is a 503, and a refused copy or a short destination is a 422 that says why."""
    try:
        return guarded(lambda: _worker_checked(call))
    except MoveError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def build_router(service: ProductionService, check_watch: Callable[..., WatchCheck] | None = None, ai_tests: AiTestRunner | None = None,
                 video_roots: Callable[[], list[str]] | None = None, allowance: VideoFolderAllowance | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/production")
    allowed = allowance or VideoFolderAllowance()

    @router.post("/ai-tests/allow")
    def allow_video_folder(request: VideoFolder) -> dict[str, str]:
        """Records the folder of a video the user picked, so the preview may serve its videos. Only folders that exist are recorded."""
        try:
            return {"folder": allowed.allow(request.folder)}
        except FolderRefused as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except FolderMissing as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @router.get("/ai-tests/video")
    def ai_test_video(path: Annotated[str, Query(min_length=1, max_length=4096)]) -> FileResponse:
        """A video for the AI test preview. Served with Range support, so the browser can seek. Refused outside the allowed folders."""
        try:
            real = preview_path(path, [*(video_roots or (lambda: []))(), *allowed.folders()])
        except PreviewRefused as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
        except PreviewMissing as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return FileResponse(real, media_type="video/quicktime" if real.lower().endswith(".mov") else "video/mp4")

    if ai_tests is not None:
        @router.post("/ai-tests", response_model=AiTestResult)
        def run_ai_test(request: AiTestRequest) -> AiTestResult:
            try:
                return ai_tests.run(request)
            except (InvalidInputError, StageError) as error:  # refused before any model call: a bad video path or an unknown variable
                raise HTTPException(status_code=422, detail=str(error)) from error

    @router.get("/defaults", response_model=Defaults)
    def defaults() -> Defaults:
        return service.defaults()

    @router.get("/passes/{pass_id}/still")
    def still(pass_id: Id, clip: Annotated[str, Query(min_length=1, max_length=260)], at: Annotated[float, Query(ge=0, allow_inf_nan=False)]) -> Response:
        return _picture_from(lambda: service.still_path(pass_id, clip, at))

    @router.get("/passes/{pass_id}/strip")
    def strip(pass_id: Id, clip: Annotated[str, Query(min_length=1, max_length=260)]) -> Response:
        return _picture_from(lambda: service.strip_path(pass_id, clip))

    @router.post("/passes/{pass_id}/timeline", response_model=TimelineOpened)
    def open_timeline(pass_id: Id) -> TimelineOpened:
        return TimelineOpened(clips=guarded(lambda: _worker_checked(lambda: service.open_timeline(pass_id))))

    @router.post("/passes/{pass_id}/cut-versions", response_model=Pass)
    def choose_cut_version(pass_id: Id, body: CutVersionChoice) -> Pass:
        return guarded(lambda: service.select_cut_version(pass_id, body.clip, body.version, body.confirm))

    @router.post("/passes/{pass_id}/cut-versions/resend", response_model=Pass)
    def resend_cuts(pass_id: Id, body: CutResend) -> Pass:
        return guarded(lambda: service.resend_cuts(pass_id, body.clip, body.confirm))

    @router.put("/passes/{pass_id}/trims", response_model=Pass)
    def save_trims(pass_id: Id, body: TrimsSave) -> Pass:
        return guarded(lambda: service.save_trims(pass_id, body.clip, body.trims))

    @router.delete("/passes/{pass_id}/trims/{clip}", response_model=Pass)
    def reset_trims(pass_id: Id, clip: Annotated[str, Path(min_length=1, max_length=260)]) -> Pass:
        return guarded(lambda: service.reset_trims(pass_id, clip))

    @router.get("/passes/{pass_id}/stages/{stage_key}/settings")
    def stage_settings(pass_id: Id, stage_key: StageKey) -> dict:
        return guarded(lambda: service.stage_settings(pass_id, stage_key))

    @router.put("/passes/{pass_id}/stages/{stage_key}/settings", response_model=Pass)
    def save_stage_settings(pass_id: Id, stage_key: StageKey, body: StageSettingsSave) -> Pass:
        return guarded(lambda: service.save_stage_settings(pass_id, stage_key, body.changes))

    @router.delete("/passes/{pass_id}/stages/{stage_key}/settings", response_model=Pass)
    def reset_stage_settings(pass_id: Id, stage_key: StageKey) -> Pass:
        return guarded(lambda: service.reset_stage_settings(pass_id, stage_key))

    @router.delete("/passes/{pass_id}/stages/{stage_key}/settings/{field}", response_model=Pass)
    def reset_stage_setting(pass_id: Id, stage_key: StageKey, field: Annotated[str, Path(min_length=1, max_length=80)]) -> Pass:
        return guarded(lambda: service.reset_stage_settings(pass_id, stage_key, field))

    @router.get("/passes/{pass_id}/clip")
    def clip(pass_id: Id, clip: Annotated[str, Query(min_length=1, max_length=260)]) -> FileResponse:
        return FileResponse(guarded(lambda: _worker_checked(lambda: service.clip_path(pass_id, clip))), media_type="video/mp4")

    @router.get("/passes/{pass_id}/output")
    def output(pass_id: Id) -> FileResponse:
        return FileResponse(guarded(lambda: service.output_path(pass_id)), media_type="video/mp4")

    @router.get("/passes/{pass_id}/thumbnail")
    def card_thumbnail(pass_id: Id) -> Response:
        return _picture_from(lambda: service.card_thumbnail_path(pass_id))

    @router.get("/batches/{batch_id}/thumbnail")
    def thumbnail(batch_id: Id) -> Response:
        return _picture_from(lambda: service.thumbnail_path(batch_id))

    @router.get("/exports", response_model=list[ExportRecord])
    def exports() -> list[ExportRecord]:
        return service.exports()

    @router.get("/passes/{pass_id}/export", response_model=ExportRecord | None)
    def export(pass_id: Id) -> ExportRecord | None:
        return guarded(lambda: service.export_for_pass(pass_id))

    @router.get("/passes/{pass_id}/queued-export", response_model=ExportRecord | None)
    def queued_export(pass_id: Id) -> ExportRecord | None:
        return guarded(lambda: service.queued_export_for_pass(pass_id))

    @router.get("/pipelines", response_model=list[PipelineChoice])
    def pipelines() -> list[PipelineChoice]:
        return service.pipelines_for_choice()

    @router.get("/batches", response_model=list[BatchCard])
    def cards() -> list[BatchCard]:
        return service.cards()

    @router.get("/batch-list", response_model=list[BatchListItem])
    def batch_list() -> list[BatchListItem]:
        return service.batch_list()

    @router.patch("/batches/{batch_id}", response_model=Batch)
    def update_batch(batch_id: Id, request: BatchUpdate) -> Batch:
        return guarded(lambda: service.update_batch(batch_id, request.name, request.output_root, request.auto_run, request.folder_template, request.pipeline_id, request.run_on,
                                                                  request.watching, request.watch_interval_minutes, request.watch_settle_minutes, request.watch_max_per_check,
                                                                  input_folder=request.input_folder))

    @router.post("/batches/{batch_id}/move/plan", response_model=MovePlanResult)
    def plan_batch_move(batch_id: Id, request: BatchMove) -> MovePlanResult:
        """What a move would copy: the count, the bytes and the room needed. Refused the same way as the move; copies nothing."""
        plan = _moving(lambda: service.plan_move(batch_id, request.run_on, request.input_folder, request.output_root))
        return MovePlanResult(count=plan.count, total_bytes=plan.total_bytes, space_needed=plan.space_needed)

    @router.post("/batches/{batch_id}/move", response_model=Batch)
    def move_batch(batch_id: Id, request: BatchMove) -> Batch:
        return _moving(lambda: service.move_batch(batch_id, request.run_on, request.input_folder, request.output_root))

    @router.post("/batches/delete", response_model=BatchesDeleted)
    def delete_batches(request: BatchesDelete) -> BatchesDeleted:
        return BatchesDeleted(deleted=guarded(lambda: service.delete_batches(request.batch_ids)))

    @router.post("/batches", response_model=Batch, status_code=201)
    def create(request: BatchCreate) -> Batch:
        return guarded(lambda: _worker_checked(lambda: service.create_batch(request.name, request.input_folder, request.pipeline_id, request.run_on, request.output_root, auto_run=request.auto_run, folder_template=request.folder_template, mode=request.mode)))

    @router.post("/folders/preview", response_model=FolderPreview)
    def preview_folders(request: FolderPreviewRequest) -> FolderPreview:
        return guarded(lambda: service.preview_folders(request.parent_folder, request.pattern, request.output_root, request.run_on))

    @router.post("/batches/bulk", response_model=BulkResult, status_code=201)
    def create_bulk(request: BulkCreate) -> BulkResult:
        return guarded(lambda: service.create_batches(request))

    @router.get("/batches/{batch_id}", response_model=BatchDetail)
    def detail(batch_id: Id) -> BatchDetail:
        batch, passes = guarded(lambda: service.detail(batch_id))
        return BatchDetail(batch=batch, passes=passes)

    @router.post("/batches/{batch_id}/check", response_model=WatchCheckResult)
    def check_watch_now(batch_id: Id) -> WatchCheckResult:
        """Looks at the batch's folder now, instead of waiting for its next interval, and adds any folder that is ready."""
        return _watch(batch_id)

    @router.post("/batches/{batch_id}/process", response_model=WatchCheckResult)
    def process_waiting_folder(batch_id: Id, folder: str) -> WatchCheckResult:
        """Adds one folder the watch is holding back while it settles, now. The folder becomes a card without waiting for it to go quiet."""
        return _watch(batch_id, add_now=frozenset({folder}))

    def _watch(batch_id: int, add_now: frozenset[str] = frozenset()) -> WatchCheckResult:
        if check_watch is None:
            raise HTTPException(status_code=503, detail="Watching is not running on this server")
        batch, _ = guarded(lambda: service.detail(batch_id))
        if not batch.watching:
            raise HTTPException(status_code=409, detail="This batch is not watching its folder")
        result = check_watch(batch_id, add_now=add_now) if add_now else check_watch(batch_id)
        return WatchCheckResult(created=result.created, waiting=result.waiting, error=result.error)

    @router.post("/batches/{batch_id}/runs", response_model=BatchDetail, status_code=201)
    def run_again(batch_id: Id, request: RunAgain) -> BatchDetail:
        guarded(lambda: service.run_again(batch_id, request.pipeline_id))
        batch, cards = guarded(lambda: service.detail(batch_id))
        return BatchDetail(batch=batch, passes=cards)

    @router.post("/passes/{pass_id}/runs", response_model=Pass, status_code=201)
    def run_card(pass_id: Id, request: RunCard) -> Pass:
        return guarded(lambda: service.run_card(pass_id, request.pipeline_id))

    @router.post("/batches/actions", response_model=ActionResults)
    def batch_actions(request: ActionRequest) -> ActionResults:
        return ActionResults(results=service.batch_actions(request.ids, request.action))

    @router.post("/passes/actions", response_model=ActionResults)
    def card_actions(request: ActionRequest) -> ActionResults:
        return ActionResults(results=service.card_actions(request.ids, request.action))

    @router.post("/passes/{pass_id}/resolve", response_model=Pass)
    def resolve(pass_id: Id, request: Resolve) -> Pass:
        return guarded(lambda: service.resolve_block(pass_id, request.choice, request.picks, request.caption))

    @router.post("/passes/{pass_id}/rerun-from", response_model=Pass)
    def rerun_from(pass_id: Id, request: RerunFrom) -> Pass:
        return guarded(lambda: service.rerun_from(pass_id, request.stage_index, request.confirm, source=request.source, cut_id=request.cut_id))

    @router.get("/passes/{pass_id}/cuts", response_model=list[CutEntry])
    def cuts(pass_id: Id) -> list[CutEntry]:
        return guarded(lambda: service.list_cuts(pass_id))

    @router.get("/passes/{pass_id}/sources")
    def sources(pass_id: Id) -> dict:
        return guarded(lambda: service.source_choices(pass_id))

    @router.post("/passes/{pass_id}/approve", response_model=StageHandoff)
    def approve(pass_id: Id, request: Approval | None = None) -> StageHandoff:
        return guarded(lambda: service.approve(pass_id, request.confirm if request else False))

    @router.get("/passes/{pass_id}/logs", response_model=LogLines)
    def logs(pass_id: Id, kind: LogKind) -> LogLines:
        entries = guarded(lambda: service.log_entries(pass_id, kind))
        return LogLines(lines=[text for _, text in entries], entries=[LogEntry(at=at, text=text) for at, text in entries])

    return router
