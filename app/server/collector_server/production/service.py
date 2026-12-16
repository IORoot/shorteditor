from __future__ import annotations

import contextlib
import os
import posixpath
import re
import shutil
import threading
import time
from datetime import datetime, timezone
from collections.abc import Callable

from pydantic import ValidationError

from collector_server.shared.handoff import HandoffClip, HandoffFolder, StageHandoff

from collector_server.shared.errors import InvalidInputError, NotFoundError, StateError
from collector_server.shared.pipeline import PipelineRef, PipelineSource
from .catalog import StageLibrary
from .final_copy import final_batch_dir, remove_batch_copies
from .output_paths import OutputFolderError, check_folder_template, check_root, output_paths, remove_inside
from .folder_scan import Candidate, ScanResult, scan_parent, scan_parent_on_worker
from .postiz_client import PostizClient, PostizError
from .models import DEFAULT_FOLDER_TEMPLATE, NORMAL_MODE, PROCESS_ON_WORKER_MODE, ActionResult, Batch, BatchMode, BatchCard, CutEntry, TrimBody, BatchListItem, BulkCreate, BulkResult, Defaults, ExportRecord, FolderPreview, LogKind, Pass, PipelineChoice, PreviewItem, Run, WorkerInfo
from .pattern import check_template, compile_pattern, render_name
from .export_repository import ExportRepository
from .stage_api import POST_AS_NEW, POST_IT, SKIP, TRY_AGAIN
from .repositories import BatchRepository, LogRepository, PassRepository, RunRepository
from .stage_api import Stage, StageStep
from . import stills
from .pieces import VideoData
from .runner import ROLLBACK, archived_cut, archived_cuts, current_cut_recipe
from .stages import cut_versions
from .stages.scan_folder import ScanFolder, ScanSettings
from .stages.postiz_export import post_blocker, replaceable_posts
from .start_points import ASSUME_PRESENT, start_points
from .validation import build_settings
from .picture_cache import BATCH, CARD, STILL, PictureCache, PictureSpec
from .proxy_cache import PROXY, STRIP, ProxyCache
from .thumbnail import THUMB_WIDTH, clip_length, first_clip, make_thumbnail
from .worker_store import ANY, LOCAL_ID, ListedWorkers, WorkerDirectory
from .batch_move import MOVE_BLOCKING_STATUSES, move_batch_files, nas_source_folder, to_nas_moves, to_worker_moves
from .move_files import TO_NAS, TO_WORKER, MovePlan



def files_run_on(run_on: str, mode: str) -> str:
    """The \"Run on\" choice that says where a batch's folders are read. A batch that processes on a worker keeps its folders on the NAS, so it reads them as \"any\" does."""
    return ANY if mode == PROCESS_ON_WORKER_MODE else run_on
from . import worker_preview
from collector_server.shared.worker import FALLBACK, Worker, WorkerUnreachable
from collector_server.shared.worker_files import LOCAL_FILES, Files, RemoteFiles
from collector_server.shared.worker_listing import WorkerFolderMissing, list_folder

_WITH_STAGE = {"running", "blocked", "failed"}


_MAX_TEXT = 1000
# which card statuses each action applies to, and how the action reads in a message
_ACTS_ON = {
    "queued": ("pause", "stop"),
    "held": ("resume", "stop"),
    "running": ("pause", "stop"),
    "paused": ("resume", "stop"),
    "stopped": ("resume",),
    "blocked": ("stop",),
    "failed": ("clear_output",),
    "approved": ("clear_output",),
}
_PAST = {"pause": "paused", "resume": "resumed", "stop": "stopped", "rerun": "run again", "delete": "deleted", "clear_output": "cleared"}
# the card's fields back to a fresh queued card; its folder, choices and output folder stay
_FRESH = {"stage_index": 0, "stage_key": "", "stages": [], "copy_times": {}, "blocked_reason": None, "blocked_choices": [], "blocked_items": [],
          "error": None, "output": None, "started_at": None, "finished_at": None}


def _visible_fields(stage) -> list[str]:  # noqa: ANN001 - a stage from the registry
    """The settings the stage's editor shows: every field except the hidden ones."""
    return [field.alias or name for name, field in stage.settings_model.model_fields.items() if not (field.json_schema_extra or {}).get("hidden")]


def _checked_settings(stage, values: dict) -> dict:  # noqa: ANN001
    """The stage's settings from raw values, checked by its model. A bad value is refused with its field named."""
    try:
        return stage.settings_model(**values).model_dump(by_alias=True)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise InvalidInputError(f"{stage.title} setting {where}: {first['msg']}") from error


def _inherited(overrides: dict[str, dict]) -> dict[str, dict]:
    """What a card's folder keeps into a new run: its choices, except picks (for one run's clips) and an export's approval and caption."""
    kept = {}
    for stage, setting in overrides.items():
        if "picks" in setting:
            continue
        setting = {name: value for name, value in setting.items() if name not in ("resend", "use_stored_once")}  # a send again or a chosen version was for one run
        if "caption_override" in setting or setting.get("choice") in (POST_IT, TRY_AGAIN, POST_AS_NEW, SKIP):
            setting = {name: value for name, value in setting.items() if name not in ("choice", "caption_override")}
        if setting:
            kept[stage] = setting
    return kept


class ProductionService:
    def __init__(self, batches: BatchRepository, passes: PassRepository, logs: LogRepository, library: StageLibrary, pipelines: PipelineSource,
                 now: Callable[[], str], default_output_root: str, worker_ids: list[str] | None = None, worker_labels: dict[str, str] | None = None,
                 runs: RunRepository | None = None, exports: ExportRepository | None = None, clock: Callable[[], float] = time.time,
                 postiz: Callable[[], PostizClient | None] = lambda: None, *, pictures: PictureCache, workers: WorkerDirectory | None = None, proxies: ProxyCache | None = None, final_root: str | None = None) -> None:
        self._clock = clock  # epoch seconds, for how long a new folder has been quiet
        self._postiz = postiz  # the Postiz connection from Settings, read when a repost's confirmation is built
        self._batches, self._passes, self._logs, self._library, self._pipelines, self._now = batches, passes, logs, library, pipelines, now
        self._runs = runs or RunRepository(passes.db)
        self._exports = exports or ExportRepository(passes.db, now)
        self._default_root = default_output_root
        self._workers: WorkerDirectory = workers if workers is not None else ListedWorkers(worker_ids or [], worker_labels)  # the Workers page's list, or the ids given
        self._lock = threading.RLock()  # two clicks at once must not make two passes
        self._pictures = pictures
        self._final_root = final_root  # the NAS folder holding worker batches' final videos
        self._proxies = proxies  # the timeline's proxies and strips of worker clips; None where nothing is kept

    def exports(self) -> list[ExportRecord]:
        return self._exports.list_all()

    def posted_count(self) -> int:
        return self._exports.count_all()

    def forget_posted(self) -> int:
        """Forgets every posted video, so each folder's next run posts as new. Refused while a card runs, since its export may be writing a record now."""
        if self._passes.running():
            raise RuntimeError("A card is running. Wait for it to finish, then forget the posted videos")
        return self._exports.forget_all()

    def export_for_pass(self, pass_id: int) -> ExportRecord | None:
        """The newest export record of a card, as the Output tab shows it."""
        self._need_pass(pass_id)
        return self._exports.for_card(pass_id)

    def queued_export_for_pass(self, pass_id: int) -> ExportRecord | None:
        """The newest record of a card that queued posts: the cut a repost is compared against."""
        self._need_pass(pass_id)
        return self._exports.for_card(pass_id, queued=True)

    def defaults(self) -> Defaults:
        return Defaults(output_root=self._default_root, workers=[WorkerInfo(id=w, label=self._workers.label(w)) for w in self._workers.ids()])

    def output_path(self, pass_id: int) -> str:
        """The finished video of a pass, but only a real file inside that batch's output folder."""
        found = self._need_pass(pass_id)
        batch = self._need_batch(found.batch_id)
        real = os.path.realpath(found.output.path) if found.output else None
        if real and os.path.isfile(real) and real.startswith(os.path.realpath(batch.output_root) + os.sep):
            return real  # the checked path is the one that gets served
        raise NotFoundError("There is no video for this pass")

    def thumbnail_path(self, batch_id: int) -> str | None:
        """A still from the first clip of a batch, from the picture cache. None when the clip cannot be read: the caller shows the placeholder."""
        batch = self._need_batch(batch_id)
        return self._first_clip_picture(batch, batch.input_folder, {}, PictureSpec(BATCH, str(batch.id)))

    def still_path(self, pass_id: int, clip: str, at: float) -> str | None:
        """A picture of one clip of the card at a time in it, from the picture cache. Only clips the scan found are allowed.
        A clip that is no longer in the card's folder (moved, renamed or off the share) gets the newest still cached for it,
        or None when there is none: the caller then shows the placeholder. Deliberate: a missing clip is not an error."""
        card = self._need_pass(pass_id)
        batch = self._need_batch(card.batch_id)
        found = self._scanned_clip(card, clip)
        if not 0 <= at < found["length"]:
            raise InvalidInputError(f"{clip} is {found['length']:.1f} s long. Pick a time inside it")
        folder = card.folder or batch.input_folder
        worker = self._preview_worker(batch)
        if worker is not None:
            return self._still_from_worker(worker, folder, clip, at)
        source = stills.find_clip(folder, clip)
        return self._pictures.picture(path=os.path.join(folder, clip), spec=PictureSpec(STILL, f"{at:.3f}"), source=source,
                                      make=lambda target: stills.make_still(source, at, target))

    def clip_path(self, pass_id: int, clip: str) -> str:
        """The file of one clip of the card, for playing it in the editor. Only clips the scan found are served."""
        card = self._need_pass(pass_id)
        batch = self._need_batch(card.batch_id)
        self._scanned_clip(card, clip)
        worker = self._preview_worker(batch)
        if worker is not None:
            proxy = self._worker_timeline_file(worker, card, batch, clip, PROXY)
            if proxy is None:
                raise NotFoundError(f"The proxy of {clip} could not be made on the worker")
            return proxy
        source = stills.find_clip(card.folder or batch.input_folder, clip)
        if source is None:
            raise NotFoundError(f"{clip} is no longer in the card's folder")
        return source

    def strip_path(self, pass_id: int, clip: str) -> str | None:
        """The strip of frames of one clip of the card, for the timeline. A clip on this computer has no strip: None.
        A clip on a worker has its strip made there when it is not kept yet. WorkerUnreachable when it cannot be made or found."""
        card = self._need_pass(pass_id)
        batch = self._need_batch(card.batch_id)
        self._scanned_clip(card, clip)
        worker = self._preview_worker(batch)
        return self._worker_timeline_file(worker, card, batch, clip, STRIP) if worker is not None else None

    def open_timeline(self, pass_id: int) -> list[str]:
        """Makes the proxy and the frame strip of every clip of the card on the batch's worker, and keeps them here, so scrubbing is quick.
        Returns the names of the clips that have both. A batch on this computer's own disk needs none: the list is empty.
        Trims are not touched: they stay in the database and are saved whether or not the worker can be reached."""
        card = self._need_pass(pass_id)
        batch = self._need_batch(card.batch_id)
        worker = self._preview_worker(batch)
        if worker is None:
            return []
        scan = next((stage for stage in card.stages if stage.key == "scan_folder"), None)
        names = [item["name"] for item in (scan.details or {}).get("clips", [])] if scan else []
        return [name for name in names if all(self._worker_timeline_file(worker, card, batch, name, kind) for kind in (PROXY, STRIP))]

    def _worker_timeline_file(self, worker: Worker, card: Pass, batch: Batch, clip: str, kind: str) -> str | None:
        """The kept proxy or strip of a clip held on a worker, made on the worker when it is not kept for this version of the clip.
        When the worker cannot be reached the file kept for the clip is used, or WorkerUnreachable is raised."""
        if self._proxies is None:
            return None
        folder = card.folder or batch.input_folder
        key = os.path.join(folder, clip)
        try:
            try:
                found = worker_preview.find_clip_on_worker(worker, folder, clip)
            except WorkerFolderMissing:
                found = None
            if found is None:
                return self._proxies.cached(batch_id=batch.id, path=key, kind=kind)
            make = (lambda: worker_preview.proxy_on_worker(worker, found.path)) if kind == PROXY else \
                   (lambda: worker_preview.strip_on_worker(worker, found.path, worker_preview.clip_length_on_worker(worker, found.path)))
            return self._proxies.fetch(batch_id=batch.id, path=key, fingerprint=found.fingerprint, kind=kind, make=make)
        except WorkerUnreachable:
            cached = self._proxies.cached(batch_id=batch.id, path=key, kind=kind)
            if cached is None:
                raise
            return cached

    def save_trims(self, pass_id: int, clip: str, trims: list[TrimBody]) -> Pass:
        """Replaces this clip's own trims on the card. They are checked against the clip's length and each other."""
        with self._lock:
            current = self._need_pass(pass_id)
            self._need_newest(current)
            if current.status == "running":
                raise StateError("Wait for the card to stop before you change its trims")
            length = self._scanned_clip(current, clip)["length"]
            ranges = sorted(((t.start, t.end) for t in trims), key=lambda r: r[0])
            for start, end in ranges:
                if not 0 <= start < end <= length:
                    raise InvalidInputError(f"A trim of {clip} must start and end inside the {length:.1f} s clip, and end after it starts")
            for (_, first_end), (second_start, _) in zip(ranges, ranges[1:]):
                if second_start < first_end:
                    raise InvalidInputError(f"Two trims of {clip} overlap. Make them separate")
            return self._write_trims(current, clip, [{"start": s, "end": e} for s, e in ranges])

    def reset_trims(self, pass_id: int, clip: str) -> Pass:
        """Drops this clip's own trims, so the render uses the AI's parts for it again."""
        with self._lock:
            current = self._need_pass(pass_id)
            self._need_newest(current)
            if current.status == "running":
                raise StateError("Wait for the card to stop before you change its trims")
            self._scanned_clip(current, clip)
            return self._write_trims(current, clip, None)

    def _write_trims(self, current: Pass, clip: str, ranges: list[dict] | None) -> Pass:
        overrides = {key: dict(value) for key, value in current.overrides.items()}
        kept = dict((overrides.get("apply_trims") or {}).get("trims", {}))
        # an empty list is kept: it means the clip is not used at all, which is not the same as no trims
        if ranges is not None:
            kept[clip] = ranges
        else:
            kept.pop(clip, None)
        if kept:
            overrides["apply_trims"] = {"trims": kept}
        else:
            overrides.pop("apply_trims", None)
        updated = self._passes.update(current.id, overrides=overrides)
        if updated is None:
            raise StateError("The card changed while you were saving. Try again")
        return updated

    def stage_settings(self, pass_id: int, stage_key: str) -> dict:
        """One stage of a card: the settings schema, then for each visible setting the pipeline's value, the card's own value and the merged value a run uses.
        Names are the schema's (camelCase), the same names the pipeline stores its settings under."""
        card = self._need_pass(pass_id)
        batch = self._need_batch(card.batch_id)
        step, stage = self._settings_stage(batch, stage_key)
        own = card.overrides.get(stage_key, {})
        pipeline = stage.settings_model(**step.settings).model_dump(by_alias=True)
        merged = stage.settings_model(**{**step.settings, **own}).model_dump(by_alias=True)
        fields = {name: {"pipeline": pipeline[name], "card": own.get(name), "merged": merged[name]} for name in _visible_fields(stage)}
        ran = [s.model_dump() for s in card.steps_used]
        now = [s.model_dump() for s in self._steps_now(batch)]
        return {"stage": stage_key, "title": stage.title, "settingsSchema": stage.settings_model.model_json_schema(by_alias=True), "fields": fields,
                "pipelineChanged": bool(ran) and ran != now}

    def save_stage_settings(self, pass_id: int, stage_key: str, changes: dict) -> Pass:
        """Keeps a partial change to one stage's settings on this card. The changed values are checked against the stage's settings model."""
        with self._lock:
            current = self._need_pass(pass_id)
            self._need_newest(current)
            self._refuse_while_waiting(current)
            step, stage = self._settings_stage(self._need_batch(current.batch_id), stage_key)
            unknown = [name for name in changes if name not in _visible_fields(stage)]
            if unknown:
                raise InvalidInputError(f"{stage.title} has no setting called {', '.join(unknown)}")
            own = dict(current.overrides.get(stage_key, {}))
            checked = _checked_settings(stage, {**step.settings, **own, **changes})
            own.update({name: checked[name] for name in changes})
            return self._write_stage(current, stage_key, own)

    def reset_stage_settings(self, pass_id: int, stage_key: str, field: str | None = None) -> Pass:
        """Drops one setting of a stage from this card, or every setting of the stage when no field is named. The pipeline's values come back."""
        with self._lock:
            current = self._need_pass(pass_id)
            self._need_newest(current)
            self._refuse_while_waiting(current)
            _, stage = self._settings_stage(self._need_batch(current.batch_id), stage_key)
            if field is not None and field not in _visible_fields(stage):
                raise InvalidInputError(f"{stage.title} has no setting called {field}")
            own = {} if field is None else {name: value for name, value in current.overrides.get(stage_key, {}).items() if name != field}
            return self._write_stage(current, stage_key, own)

    @staticmethod
    def _refuse_while_waiting(current: Pass) -> None:
        if current.status in ("queued", "running"):
            raise StateError("Wait for the card to stop before you change its settings")

    def _steps_now(self, batch: Batch) -> list[StageStep]:
        """The steps the batch's pipeline has now (or the batch's own steps for a batch made before pipelines)."""
        ref = self._pipelines.get_pipeline(batch.pipeline_id) if batch.pipeline_id is not None else None
        return ref.steps if ref else batch.steps

    def _settings_stage(self, batch: Batch, stage_key: str) -> tuple[StageStep, Stage]:
        """The batch's pipeline step for a stage, with the stage's registry entry. NotFoundError when the pipeline has no such stage."""
        step = next((s for s in self._steps_now(batch) if s.key == stage_key), None)
        if step is None or not self._library.known(stage_key):
            raise NotFoundError(f"{stage_key} is not a stage of this batch's pipeline")
        return step, self._library.registry.get(stage_key)

    def _write_stage(self, current: Pass, stage_key: str, own: dict) -> Pass:
        overrides = {key: dict(value) for key, value in current.overrides.items()}
        if own:
            overrides[stage_key] = own
        else:
            overrides.pop(stage_key, None)
        updated = self._passes.update(current.id, only_if_status=current.status, overrides=overrides)
        if updated is None:
            raise StateError("The card changed while you were saving. Try again")
        return updated

    @staticmethod
    def _scanned_clip(card: Pass, clip: str) -> dict:
        """The scan's entry for one clip of the card, or NotFoundError when the card has no such clip."""
        scan = next((stage for stage in card.stages if stage.key == "scan_folder"), None)
        listed = (scan.details or {}).get("clips", []) if scan else []
        found = next((item for item in listed if item["name"] == clip), None)
        if found is None:
            raise NotFoundError(f"{clip} is not a clip of this card")
        return found

    def card_thumbnail_path(self, pass_id: int) -> str | None:
        """A still from the first clip in the card's own folder, from the picture cache. None when the clip cannot be read."""
        card = self._need_pass(pass_id)
        batch = self._need_batch(card.batch_id)
        return self._first_clip_picture(batch, card.folder or batch.input_folder, card.overrides.get("scan_folder", {}), PictureSpec(CARD, str(card.id)))

    def _first_clip_picture(self, batch: Batch, folder: str, own: dict, spec: PictureSpec) -> str | None:
        """The picture of the first clip the scan would keep in this folder. It is cached under the folder's path, so it still
        shows when the folder cannot be reached. A reachable folder with no clip in it is a 404, unless a picture is cached
        for that folder, in which case the cached picture is returned, as the spec says."""
        worker = self._preview_worker(batch)
        if worker is not None:
            return self._first_clip_picture_from_worker(worker, batch, folder, own, spec)
        clip = self._first_scanned_clip(batch, folder, own)
        picture = self._pictures.picture(path=folder, spec=spec, source=clip, make=lambda target: make_thumbnail(clip, target))
        if picture is None and clip is None and os.path.isdir(folder):
            raise NotFoundError("There is no clip in this folder yet")
        return picture

    def _preview_worker(self, batch: Batch) -> Worker | None:
        """The worker that holds this batch's clips, or None when they are on this computer's own disk.
        Which worker a batch is tied to is its "Run on" choice; "any" is not one worker, so it is read locally."""
        return self._worker_named(files_run_on(batch.run_on, batch.mode))

    def _worker_named(self, run_on: str) -> Worker | None:
        """The worker a "Run on" choice names, or None for "any", this computer, or a name that is not a worker."""
        if run_on in (ANY, LOCAL_ID) or not self._workers.has(run_on):
            return None
        get = getattr(self._workers, "worker", None)  # a service given only worker names cannot reach one
        return get(run_on) if get is not None else None

    def _cut_root(self, batch: Batch) -> str:
        """Where the batch's saved Detect action results live: on the NAS data folder for a batch tied to a worker (its own folders are on the worker), otherwise next to its results."""
        bound = self._preview_worker(batch) is not None
        return cut_versions.store_root(self._final_root if bound and self._final_root else batch.output_root)

    def _files_for(self, batch: Batch) -> Files:
        """The disk a batch's results are on: its worker's when it is tied to one, otherwise this computer's."""
        return self._files_on(files_run_on(batch.run_on, batch.mode))

    def _files_on(self, run_on: str) -> Files:
        worker = self._worker_named(run_on)
        return RemoteFiles(worker) if worker is not None else LOCAL_FILES

    def _first_clip_picture_from_worker(self, worker: Worker, batch: Batch, folder: str, own: dict, spec: PictureSpec) -> str | None:
        """Like _first_clip_picture, but the clip is on the worker: its frame is taken there and only the picture comes back.
        When the worker cannot be reached the picture kept for the folder is used, or WorkerUnreachable is raised."""
        try:
            kept = self._scan_rule(batch, own, lambda path: worker_preview.clip_length_on_worker(worker, path))
            try:
                clip = worker_preview.first_clip_on_worker(worker, folder, kept)
            except WorkerFolderMissing:
                return self._pictures.cached(path=folder, spec=spec)
            if clip is None:
                cached = self._pictures.cached(path=folder, spec=spec)
                if cached is None:
                    raise NotFoundError("There is no clip in this folder yet")
                return cached
            return self._pictures.worker_picture(path=folder, spec=spec, fingerprint=clip.fingerprint, make=lambda: self._thumbnail_on_worker(worker, clip.path))
        except WorkerUnreachable:
            cached = self._pictures.cached(path=folder, spec=spec)
            if cached is None:
                raise
            return cached

    @staticmethod
    def _thumbnail_on_worker(worker: Worker, clip: str) -> bytes | None:
        """A second in, or the first frame when the clip is shorter than that: the same rule as the local thumbnail."""
        for at in ("1", "0"):
            data = worker_preview.frame_on_worker(worker, clip, at, width=THUMB_WIDTH, pixel_format="yuvj420p", output_options=("-strict", "unofficial"))
            if data:
                return data
        return None

    def _still_from_worker(self, worker: Worker, folder: str, clip: str, at: float) -> str | None:
        spec, key = PictureSpec(STILL, f"{at:.3f}"), os.path.join(folder, clip)
        try:
            try:
                found = worker_preview.find_clip_on_worker(worker, folder, clip)
            except WorkerFolderMissing:
                found = None
            if found is None:
                return self._pictures.cached(path=key, spec=spec)
            return self._pictures.worker_picture(path=key, spec=spec, fingerprint=found.fingerprint,
                                                 make=lambda: worker_preview.frame_on_worker(worker, f"file:{found.path}", f"{at:.3f}", width=stills.STILL_WIDTH))
        except WorkerUnreachable:
            cached = self._pictures.cached(path=key, spec=spec)
            if cached is None:
                raise
            return cached

    def _first_scanned_clip(self, batch: Batch, folder: str, own: dict) -> str | None:
        """The first clip the scan stage would keep: the same file types, name rule, chosen source and shortest length."""
        return first_clip(folder, self._scan_rule(batch, own, clip_length))

    def _scan_rule(self, batch: Batch, own: dict, length_of: Callable[[str], float]) -> Callable[[str], bool]:
        """Whether the scan stage would keep a clip: its file type, name rule, chosen source and shortest length.
        `length_of` reads a clip's length, on this computer or on a worker."""
        try:
            step, stage = self._settings_stage(batch, "scan_folder")
            settings = stage.settings_model(**{**step.settings, **own})
        except NotFoundError:  # a pipeline with no scan stage: the scan's own defaults
            settings = ScanSettings()
        wanted = {"." + ext.lower().lstrip(".") for ext in settings.extensions}

        def kept(path: str) -> bool:
            name = os.path.basename(path)
            if os.path.splitext(path)[1].lower() not in wanted:
                return False
            if settings.source:
                if name != settings.source:
                    return False
            elif not ScanFolder._name_matches(name, settings):
                return False
            length = length_of(path)
            return length > 0 and length >= settings.min_length

        return kept

    def pipelines_for_choice(self) -> list[PipelineChoice]:
        """The switched-on pipelines a new batch or watch can use."""
        return [PipelineChoice(id=p.id, name=p.name, stage_count=sum(1 for s in p.steps if s.enabled)) for p in self._pipelines.enabled_pipelines()]

    def check_pipeline(self, steps: list[StageStep]) -> list[str]:
        return self._library.check_pipeline(steps)

    def pipeline_ref(self, pipeline_id: int | None) -> PipelineRef | None:
        return self._pipelines.get_pipeline(pipeline_id) if pipeline_id is not None else None

    def _usable(self, pipeline_id: int) -> PipelineRef:
        ref = self._pipelines.get_pipeline(pipeline_id)
        if ref is None:
            raise InvalidInputError("That pipeline does not exist")
        if not ref.enabled:
            raise InvalidInputError(f"Pipeline '{ref.name}' is off. Switch it on, then try again")
        return ref

    def _resolve(self, pipeline_id: int | None, steps: list[StageStep] | None) -> tuple[list[StageStep], int | None]:
        """The steps a new batch or watch runs with. Without a pipeline only old Custom watches get here, with their own steps."""
        if pipeline_id is None:
            return list(steps or []), None
        return self._usable(pipeline_id).steps, pipeline_id

    def create_batch(self, name: str, input_folder: str, pipeline_id: int | None, run_on: str, output_root: str | None,
                     steps: list[StageStep] | None = None, folders: list[str] | None = None, folder_pattern: str | None = None,
                     auto_run: bool = True, folder_template: str | None = None, ignore_subfolders: bool = False,
                     watching: bool = False, watch_interval_minutes: int = 5, watch_settle_minutes: int = 10, watch_max_per_check: int = 20, allow_any: bool = False,
                     mode: BatchMode = NORMAL_MODE) -> Batch:
        """allow_any lets a batch made from an old watch keep "any". Every other new batch must name a worker once one exists.
        A batch in the process_on_worker mode must name a worker, and its folders are checked on the NAS."""
        if mode == PROCESS_ON_WORKER_MODE or not allow_any:
            self._require_worker(run_on, mode)
        files = files_run_on(run_on, mode)
        steps, pipeline_id = self._resolve(pipeline_id, steps)
        name = name.strip()
        if not name or len(name) > 120 or any(ord(c) < 32 for c in name):
            raise InvalidInputError("The batch needs a name of up to 120 characters")
        template = self._checked_template(folder_template)
        root = self._check_settings(steps, run_on, output_root, input_folder, mode=mode)
        if not os.path.isabs(input_folder):
            raise InvalidInputError("The input folder must be an absolute path")
        disk = self._files_on(files)  # the worker's disk for a batch tied to one: its folders are not on this computer
        if not disk.isdir(input_folder):
            raise InvalidInputError(f"The folder {input_folder} does not exist" + (" on the worker" if disk is not LOCAL_FILES else ""))
        self._check_apart(input_folder, root, disk)
        if folders is None:
            folders = self._card_folders_for(files, input_folder)  # the scan is slow, so it is done before the lock is taken
        with self._lock:
            stored = [] if pipeline_id is not None else steps  # a pipeline batch reads its steps from the pipeline
            batch = self._batches.create(name, input_folder, pipeline_id, stored, run_on, root, self._now(), folder_pattern, auto_run, template, ignore_subfolders,
                                         watching, watch_interval_minutes, watch_settle_minutes, watch_max_per_check, mode=mode)
            try:
                self._start_run(batch, folders)
            except Exception:
                self._batches.delete(batch.id)  # never leave a batch that has no card
                raise
        return batch

    def scan_folders(self, run_on: str, parent: str, pattern: re.Pattern[str]) -> ScanResult:
        """The folders inside `parent` that match the pattern, read on the worker the batch is tied to, or on this computer."""
        worker = self._worker_named(run_on)
        return scan_parent(parent, pattern) if worker is None else scan_parent_on_worker(worker, parent, pattern)

    @staticmethod
    def _folders_with_videos(scan: ScanResult, disk: Files = LOCAL_FILES) -> list[str]:
        """Each folder that has videos and could be read fully, once even when two links point at it."""
        seen: set[str] = set()
        folders: list[str] = []
        for c in scan.matches:
            real = os.path.realpath(c.path) if disk is LOCAL_FILES else c.path  # a worker's folders are not links on this disk
            if c.clip_count == 0 or c.incomplete or c.name.startswith(".") or real in seen:
                continue
            seen.add(real)
            folders.append(c.path)
        return folders

    @classmethod
    def _card_folders(cls, input_folder: str) -> list[str]:
        """One card per sub-folder that holds videos. A folder with no such sub-folder is one card itself."""
        folders = cls._folders_with_videos(scan_parent(input_folder, re.compile(".*")))
        return folders or [input_folder]

    def _card_folders_for(self, run_on: str, input_folder: str) -> list[str]:
        worker = self._worker_named(run_on)
        return self._card_folders(input_folder) if worker is None else self._card_folders_on_worker(worker, input_folder)

    @staticmethod
    def _card_folders_on_worker(worker: Worker, input_folder: str) -> list[str]:
        """Like _card_folders, for a folder on a worker: one card per sub-folder that holds videos, or the folder itself."""
        try:
            names = [name for name in list_folder(worker, input_folder).folders if not name.startswith(".")]
        except WorkerFolderMissing as error:
            raise InvalidInputError(f"The folder {input_folder} cannot be read on the worker") from error
        folders = [posixpath.join(input_folder, name) for name in names if worker_preview.videos_on_worker(worker, posixpath.join(input_folder, name))]
        return folders or [input_folder]

    def _batch_folders(self, batch: Batch) -> list[str]:
        """A batch made from many folders runs the folders its pattern matches now; any other batch runs its sub-folders."""
        if batch.ignore_subfolders:
            return [batch.input_folder]
        if batch.folder_pattern is None:
            return self._card_folders_for(files_run_on(batch.run_on, batch.mode), batch.input_folder)
        folders = self._folders_with_videos(self.scan_folders(files_run_on(batch.run_on, batch.mode), batch.input_folder, compile_pattern(batch.folder_pattern)), self._files_for(batch))
        if not folders:
            raise InvalidInputError("No folder matches this batch's pattern any more, so there is nothing to run")
        return folders

    def _start_run(self, batch: Batch, folders: list[str], overrides: dict[str, dict[str, dict]] | None = None) -> Run:
        """A new run with one card per folder: queued when the batch runs by itself, held until started when not.
        The batch's older runs are removed; their output files stay on disk. Call with the lock held."""
        run = self._runs.create(batch.id, self._now())
        status = "queued" if batch.auto_run else "held"
        for folder in folders:
            self._passes.create(batch.id, self._now(), (overrides or {}).get(folder), run_id=run.id, folder=folder, status=status)
        self._runs.delete_except(batch.id, run.id)
        return run

    @staticmethod
    def _checked_template(folder_template: str | None) -> str:
        """The folder name template to store: the default when none is given, otherwise one that passes the checks."""
        template = (folder_template or "").strip() or DEFAULT_FOLDER_TEMPLATE  # empty means the default, as for the output folder
        try:
            check_folder_template(template)
        except OutputFolderError as error:
            raise InvalidInputError(str(error)) from error
        return template

    def _require_worker(self, run_on: str, mode: BatchMode = NORMAL_MODE) -> None:
        """A new batch names a worker once Settings lists one besides "This computer" (a Mac or other SSH worker). "Any" is only for batches made before this rule; with no such worker listed it still works.
        A batch that processes on a worker must name one, even when none other rule would."""
        if run_on == FALLBACK:
            if mode != PROCESS_ON_WORKER_MODE:
                raise InvalidInputError("Fallback order keeps the batch's folders on the NAS, so turn on Process on worker")
            if not any(worker_id != LOCAL_ID for worker_id in self._workers.ids()):
                raise InvalidInputError("Add a worker in Settings before choosing Fallback order")
            return
        if mode == PROCESS_ON_WORKER_MODE:
            if run_on in (ANY, LOCAL_ID) or not self._workers.has(run_on):
                raise InvalidInputError("Choose a worker to process this batch on")
            return
        if run_on == ANY and any(worker_id != LOCAL_ID for worker_id in self._workers.ids()):
            raise InvalidInputError("Choose a worker to run this batch on")

    def _require_switch(self, run_on: str) -> None:
        """What an existing process-on-worker batch can switch to: one SSH worker, Fallback order, or Any worker."""
        if run_on != ANY:
            self._require_worker(run_on, PROCESS_ON_WORKER_MODE)
        elif not any(worker_id != LOCAL_ID for worker_id in self._workers.ids()):
            raise InvalidInputError("Add a worker in Settings before choosing Any worker")

    def _check_settings(self, steps: list[StageStep], run_on: str, output_root: str | None, *paths: str, mode: BatchMode = NORMAL_MODE) -> str:
        """The checks every new batch needs, before anything is created. Returns the output folder to use."""
        root = output_root or (self.default_output_for(paths[0]) if paths else self._default_root)
        if max(len(root), len(run_on), *(len(p) for p in paths)) > _MAX_TEXT:
            raise InvalidInputError("A path or worker name is too long")
        try:
            check_root(root, self._files_on(files_run_on(run_on, mode)))
        except OutputFolderError as error:
            raise InvalidInputError(str(error)) from error
        if run_on not in (ANY, FALLBACK) and not self._workers.has(run_on):
            raise InvalidInputError(f"There is no worker called {run_on}")
        self._require_valid(steps)
        return root

    def default_output_for(self, input_folder: str) -> str:
        """Where output goes when none is chosen: an "output" folder beside the input folder, never inside it."""
        parent = os.path.dirname(os.path.normpath(input_folder))
        return os.path.join(parent, "output") if parent and parent != os.sep else self._default_root

    @staticmethod
    def _check_apart(input_folder: str, root: str, disk: Files = LOCAL_FILES) -> None:
        source, target = disk.realpath(input_folder), disk.realpath(root)
        if source == os.sep:
            raise InvalidInputError("The input folder cannot be the top of the disk")
        if source == target or target.startswith(source + os.sep) or source.startswith(target + os.sep):
            raise InvalidInputError("The output folder and the input folder must not overlap")

    @property
    def lock(self) -> threading.RLock:  # type: ignore[valid-type]
        """Held while deciding which folders get a batch, so two creators never batch the same folder."""
        return self._lock

    def check_folder_settings(self, parent: str, pattern: str, name_template: str, pipeline_id: int | None, run_on: str, output_root: str | None,
                              steps: list[StageStep] | None = None, mode: BatchMode = NORMAL_MODE):  # noqa: ANN201
        """Everything a bulk create or a watch needs to be valid, checked before anything is saved. Returns the compiled pattern."""
        self._check_parent(parent)
        disk = self._files_on(files_run_on(run_on, mode))  # the worker's disk for a batch tied to one: its folders are not on this computer
        if not disk.isdir(parent):
            raise InvalidInputError(f"The folder {parent} does not exist" + (" on the worker" if disk is not LOCAL_FILES else ""))
        compiled = compile_pattern(pattern)
        check_template(name_template, compiled)
        root = self._check_settings(self._resolve(pipeline_id, steps)[0], run_on, output_root, parent, mode=mode)
        self._check_apart(parent, root, disk)
        return compiled

    def preview_folders(self, parent: str, pattern: str, output_root: str | None = None, run_on: str = ANY) -> FolderPreview:
        self._check_parent(parent)
        compiled = compile_pattern(pattern)
        if output_root:
            self._check_apart(parent, output_root, self._files_on(run_on))
        scan = self.scan_folders(run_on, parent, compiled)
        taken = self.taken_folders()
        return FolderPreview(matches=[self._item(c, taken, self._parent_batched(parent, pattern)) for c in scan.matches],
                             not_matching=scan.not_matching, truncated=scan.truncated)

    @staticmethod
    def _check_parent(parent: str) -> None:
        if not os.path.isabs(parent):
            raise InvalidInputError("The parent folder must be an absolute path")

    def create_batches(self, request: BulkCreate) -> BulkResult:
        # One batch for the parent folder. Each folder the pattern matches that has videos is a card.
        # Ignoring subfolders makes the parent folder the one card, and the pattern is not used.
        pattern = "^.+$" if request.ignore_subfolders else request.pattern
        if request.watching:
            self._check_watch(request.ignore_subfolders, request.watch_interval_minutes, request.watch_settle_minutes, request.watch_max_per_check)
        self._require_worker(request.run_on, request.mode)  # before the slow scan
        files = files_run_on(request.run_on, request.mode)
        compiled = self.check_folder_settings(request.parent_folder, pattern, request.name_template, request.pipeline_id, request.run_on, request.output_root, mode=request.mode)
        check_template(request.name_template, re.compile(""))  # the batch is named once, from the parent folder, so only {name} can be used
        scan = None if request.ignore_subfolders else self.scan_folders(files, request.parent_folder, compiled)  # the slow part, done before the lock is taken
        folders = [request.parent_folder] if scan is None else self._folders_with_videos(scan, self._files_on(files))
        parent_name = os.path.basename(os.path.normpath(request.parent_folder))
        name = request.name.strip() if request.name and request.name.strip() else render_name(request.name_template, re.match("", ""), parent_name)
        with self._lock:  # the check and the creation are one step, so two requests never make the same batch
            taken = self.taken_folders()
            if self._parent_batched(request.parent_folder, None if request.ignore_subfolders else request.pattern):
                raise InvalidInputError("This folder already has a batch. Run that batch again to pick up new folders")
            folders = [f for f in folders if os.path.realpath(f) not in taken]  # a folder already in a batch stays in that batch
            if request.watching and not request.watch_existing:
                folders = []  # the folders already there are skipped for good; only ones that appear later become cards
            elif not folders and not request.watching:  # a watching batch can start with nothing there yet
                raise InvalidInputError("Nothing to create: no folder that matches the pattern has videos or is not already batched")
            batch = self.create_batch(name, request.parent_folder, request.pipeline_id, request.run_on, request.output_root,
                                      folders=folders, folder_pattern=None if request.ignore_subfolders else request.pattern, auto_run=request.auto_run,
                                      folder_template=request.folder_template, ignore_subfolders=request.ignore_subfolders, watching=request.watching,
                                      watch_interval_minutes=request.watch_interval_minutes, watch_settle_minutes=request.watch_settle_minutes,
                                      watch_max_per_check=request.watch_max_per_check, mode=request.mode)
            if request.watching:
                self._batches.mark_seen(batch.id, folders, self._now())  # a card deleted later is not added again by the watch
                if not request.watch_existing and scan is not None:
                    self._skip_settled(batch, scan)
        if scan is None:
            return BulkResult(created=[batch], skipped=[])
        chosen = set(folders)
        skipped = [self._item(c, taken, batched=False) for c in scan.matches if c.path not in chosen]
        return BulkResult(created=[batch], skipped=skipped)

    def _check_watch(self, ignore_subfolders: bool, interval: int | None, settle: int | None, per_check: int | None) -> None:
        if ignore_subfolders:
            raise InvalidInputError("Only a batch made from subfolders can keep watching")
        for value, low, high, what in ((interval, 1, 1440, "The check interval"), (settle, 0, 1440, "The settle time"), (per_check, 1, 100, "The most folders per check")):
            if value is not None and not low <= value <= high:
                raise InvalidInputError(f"{what} must be between {low} and {high}")

    def _skip_settled(self, batch: Batch, scan) -> None:  # noqa: ANN001
        """The folders already there, and settled, are not for the watch to add later. Ones still being copied stay eligible."""
        settled = [c.path for c in scan.matches if c.clip_count > 0 and not c.incomplete and (c.newest_change is None or self._clock() - c.newest_change >= batch.watch_settle_minutes * 60)]
        self._batches.mark_seen(batch.id, settled, self._now())

    def add_cards(self, batch_id: int, folders: list[str]) -> int:
        """New cards in the batch's newest run, queued when the batch runs by itself and held when not. Used by a batch's watch."""
        with self._lock:
            batch = self._need_batch(batch_id)
            run = self._runs.latest(batch_id) or self._runs.create(batch_id, self._now())
            status = "queued" if batch.auto_run else "held"
            for folder in folders:
                self._passes.create(batch.id, self._now(), None, run_id=run.id, folder=folder, status=status)
            self._batches.mark_seen(batch_id, folders, self._now())
            return len(folders)

    def taken_folders(self) -> set[str]:
        """Every folder a batch already covers: each batch's input folder and each card's folder."""
        folders = {os.path.realpath(batch.input_folder) for batch in self._batches.list()}
        return folders | {os.path.realpath(folder) for folder in self._passes.folders()}

    def _parent_batched(self, parent: str, pattern: str | None) -> bool:
        """Does a batch already cover this parent folder for this pattern? Another batch on the same parent with a different
        pattern (for example _Sat-class beside _Sat-coach) is fine. A batch of the whole parent, or with the same pattern, is not."""
        real = os.path.realpath(parent)
        return any(
            os.path.realpath(batch.input_folder) == real and (pattern is None or batch.ignore_subfolders or batch.folder_pattern in (None, pattern))
            for batch in self._batches.list()
        )

    @staticmethod
    def _item(candidate: Candidate, taken: set[str], batched: bool) -> PreviewItem:
        if candidate.incomplete:
            status = "unreadable"
        elif candidate.clip_count == 0:
            status = "no_videos"
        elif batched or os.path.realpath(candidate.path) in taken:
            status = "already_batched"
        else:
            status = "will_create"
        return PreviewItem(name=candidate.name, path=candidate.path, clip_count=candidate.clip_count, status=status)

    def run_again(self, batch_id: int, pipeline_id: int | None) -> Run:
        with self._lock:
            batch = self._need_batch(batch_id)
            latest = self._runs.latest(batch_id)  # a batch left without a run can start again
            cards = self._passes.for_run(latest.id) if latest else []
            if any(c.status in ("queued", "running") for c in cards):
                raise StateError("This batch is waiting or running. Pause or stop it first")
            if pipeline_id is not None:
                self._usable(pipeline_id)
                self._batches.set_pipeline(batch.id, pipeline_id)
            elif batch.pipeline_id is None:
                raise InvalidInputError("Choose a pipeline for this batch first")
            # Each card keeps its folder's choices, except picks, which were for one run's clips.
            inherited = {c.folder: _inherited(c.overrides) for c in cards}
            return self._start_run(batch, self._batch_folders(batch), inherited)

    def resolve_block(self, pass_id: int, choice: str, picks: list[int] | None = None, caption: str | None = None) -> Pass:
        with self._lock:
            current = self._need_pass(pass_id)
            self._need_newest(current)
            if current.status != "blocked":
                raise StateError("Only a blocked pass can be resolved")
            if choice not in current.blocked_choices:
                raise InvalidInputError(f"{choice} is not one of the choices: {', '.join(current.blocked_choices)}")
            if picks is not None and (not picks or not all(0 <= i < len(current.blocked_items) for i in picks)):
                raise InvalidInputError("Pick clips from the list shown")
            setting = {"picks": sorted(set(picks))} if picks is not None else {"choice": choice}
            if caption is not None:
                setting["caption_override"] = caption
            overrides = {**current.overrides, current.stage_key: {**current.overrides.get(current.stage_key, {}), **setting}}  # a caption edited earlier stays
            again = self._resume_point(current)
            updated = self._passes.update(pass_id, only_if_status="blocked", status="queued", overrides=overrides, blocked_reason=None, blocked_choices=[], blocked_items=[], **again)
            if updated is None:
                raise StateError("The pass changed while you were choosing")
            if choice == TRY_AGAIN:
                self._exports.mark_checked(pass_id)
            return updated

    def _resume_point(self, card: Pass) -> dict:
        """Where a blocked card carries on once a choice is made: the stage that blocked, with the stages before it kept.
        Nothing is returned (the whole card runs again) when that stage cannot be found or a kept stage's output is gone or changed."""
        batch = self._need_batch(card.batch_id)
        steps = card.steps_used or self._steps_now(batch)
        active = [s for s in steps if s.enabled]
        index = card.stage_index
        if not 0 < index < len(active) or active[index].key != card.stage_key:
            return {}
        points = start_points(card.status, card.id, card.overrides, card.stages, steps, self._library, self._cut_root(batch), self._files_for(batch))
        if not points.allowed[index]:
            return {}
        return {"resume_at": index, "stages": [row.model_dump(mode="json") for row in card.stages[:index]]}

    _CUTS_CHANGEABLE = ("failed", "review", "approved", "stopped", "blocked")

    def _detect_step(self, card: Pass) -> str:
        step = next((s.key for s in card.steps_used if s.enabled and s.key == "detect_action"), None)
        if step is None:
            raise StateError("This card has no Detect action stage")
        return step

    def _part_cards_need_confirm(self, parts: list[Pass], steps: list[StageStep]) -> str | None:
        """Call with the lock held. A run that makes the split again changes the part cards: refused while one is running, and the message
        when a queued part card has a Postiz record that would be replaced. None when no part card needs a confirm."""
        if any(part.status == "running" for part in parts):
            raise StateError("A part card of this card is running. Stop it first")
        return next((msg for part in parts if (msg := self._replace_needs_confirm(part, part.steps_used or steps, 0))), None)

    def _run_again_with_cuts(self, card: Pass, step: str, confirm: bool, **setting) -> Pass:  # noqa: ANN003
        """Call with the lock held. The whole card runs again; Detect action reads the choice from the version store or the one-time resend.
        The run makes the split again, so it gets the same part-card guards as a run through the limit stage."""
        if card.status not in self._CUTS_CHANGEABLE:
            raise StateError(f"A {card.status} card cannot change its cut points now")
        if card.status in ("review", "approved") and not confirm:
            raise StateError("This card is finished. Send confirm to run it again with different cut points")
        batch = self._need_batch(card.batch_id)
        steps = card.steps_used or self._steps_now(batch)
        parts = self._passes.children(card.id)
        if parts and any(s.enabled and s.key == "limit_length" for s in steps):
            needs = self._part_cards_need_confirm(parts, steps)
            if needs and not confirm:
                raise StateError(needs)
        overrides = {**card.overrides, step: {**card.overrides.get(step, {}), **setting}} if setting else card.overrides
        updated = self._passes.update(card.id, only_if_status=card.status, status="queued", overrides=overrides, resume_at=None, **_FRESH)
        if updated is None:
            raise StateError("The card changed while you acted on it. Try again")
        return updated

    def select_cut_version(self, pass_id: int, clip_key: str, number: int, confirm: bool = False) -> Pass:
        """Use a stored version of a clip's cut points in this card, then run the card again. The model is not asked."""
        with self._lock:
            card = self._need_pass(pass_id)
            self._need_newest(card)
            step = self._detect_step(card)
            if card.status not in self._CUTS_CHANGEABLE:
                raise StateError(f"A {card.status} card cannot change its cut points now")
            root = self._cut_root(self._need_batch(card.batch_id))
            if not any(v["number"] == number for v in cut_versions.list_versions(root, clip_key)):
                raise StateError(f"This clip has no version {number}")
            if card.status in ("review", "approved") and not confirm:
                raise StateError("This card is finished. Send confirm to run it again with different cut points")
            updated = self._run_again_with_cuts(card, step, confirm, use_stored_once=True)
            cut_versions.select(root, clip_key, card.id, number)  # after the card is queued, so a failed change leaves the choice alone
            return updated

    def resend_cuts(self, pass_id: int, clip_key: str | None, confirm: bool = False) -> Pass:
        """Send one clip (or every clip, with no clip key) to the model again as a new version, then run the card again."""
        with self._lock:
            card = self._need_pass(pass_id)
            self._need_newest(card)
            return self._run_again_with_cuts(card, self._detect_step(card), confirm, resend=[clip_key] if clip_key else ["*"], use_stored_once=True)

    def _replace_needs_confirm(self, card: Pass, steps: list[StageStep], start: int) -> str | None:
        """The message when a run from this stage reaches Post-iz with a queued record, which replaces the video on those posts. None when it does not.
        A run that stops in Review before Post-iz does not reach it: its approval asks instead."""
        record = self._exports.for_card(card.id)
        if record is None or record.status != "queued":
            return None
        active = [step for step in steps if step.enabled]
        post = next((i for i, step in enumerate(active) if step.key == "postiz_export"), None)
        if post is None or post < start:
            return None
        stage = self._library.registry.get("postiz_export")
        settings = build_settings(stage, {**active[post].settings, **card.overrides.get("postiz_export", {})})
        if post > start and getattr(stage, "holds_for_approval", lambda _: False)(settings):
            return None
        names = self._channels_to_replace(record)
        if names is None:  # never a guess at the channels
            return "This run replaces the video on the queued posts in Postiz, but Postiz could not be checked, so the channels are not listed. Only the video changes"
        if not names:  # no post is on the original video: the replace sends nothing, so there is nothing to confirm
            return None
        channels = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        return f"This run replaces the video on {channels} queued in Postiz. Only the video changes"

    def _channels_to_replace(self, record: ExportRecord) -> list[str] | None:
        """The channels whose posts a replace of this record would change, read from the record's Postiz group. None when Postiz cannot be read."""
        client = self._postiz()
        if client is None or record.group_id is None:
            return None
        try:
            found = client.group_posts(record.group_id)
        except PostizError:
            return None
        now = datetime.now(timezone.utc)
        posts = replaceable_posts(record, found)
        for post in posts:  # a blocked post refuses the repost here, before anything changes, and names its channel
            blocker = post_blocker(post, now)
            if blocker:
                raise StateError(blocker)
        return [post.channel.name or post.channel.identifier for post in posts]

    def source_choices(self, pass_id: int) -> dict:
        """The videos a card can use as its source: the video names in its folder, and the one chosen now ('' for every video)."""
        card = self._need_pass(pass_id)
        batch = self._need_batch(card.batch_id)
        step, stage = self._settings_stage(batch, "scan_folder")
        own = card.overrides.get("scan_folder", {})
        folder = card.folder or batch.input_folder
        options = stage.source_names(folder, stage.settings_model(**{**step.settings, **own})) if os.path.isdir(folder) else []
        return {"current": own.get("source", ""), "options": options}

    def list_cuts(self, pass_id: int) -> list[CutEntry]:
        """The cuts a card keeps: the one it uses now, then the earlier ones, newest first. A rollback restores one of the earlier ones."""
        card = self._need_pass(pass_id)
        batch = self._need_batch(card.batch_id)
        folder = output_paths(batch, card.id, card.number)[0]
        disk = self._files_for(batch)
        entries = []
        if isinstance(card.output, VideoData):
            recipe = current_cut_recipe(folder, disk) or {}
            entries.append(CutEntry(id=recipe.get("id"), current=True, restorable=False, trimmed_clips=len(recipe.get("trims") or {}),
                                    source=recipe.get("source"), made_at=recipe.get("madeAt")))
        for cut in archived_cuts(folder, disk):
            recipe = cut["recipe"] or {}
            entries.append(CutEntry(id=cut["id"], current=False, restorable=cut["recipe"] is not None, trimmed_clips=len(recipe.get("trims") or {}),
                                    source=recipe.get("source"), made_at=recipe.get("madeAt")))
        return entries

    def rerun_from(self, pass_id: int, stage_index: int, confirm: bool = False, source: str | None = None, cut_id: int | None = None) -> Pass:
        """Run a card again from one stage. The stages before it keep their saved output and are not run again.
        source, when given, is the card's one source video: the run starts at the scan, which reads it.
        cut_id restores that earlier cut in place of the cut this run would make: a rollback, through the same replace path.
        The card's trims and source become the restored cut's, so the record the rollback queues stores the cut that is posted."""
        with self._lock:
            card = self._need_pass(pass_id)
            self._need_newest(card)
            batch = self._need_batch(card.batch_id)
            steps = card.steps_used or self._steps_now(batch)
            active = [s for s in steps if s.enabled]
            if source is not None:
                stage_index = next((i for i, s in enumerate(active) if s.key == "scan_folder"), None)
                if stage_index is None:
                    raise StateError("This card's pipeline has no Scan folder stage, so its source cannot change")
                choices = self.source_choices(pass_id)["options"]
                if len(choices) < 2:
                    raise InvalidInputError("This card's folder holds only one video, so there is no other source to choose")
                if source and source not in choices:
                    raise InvalidInputError(f"{source} is not a video in this card's folder")
            if not 0 <= stage_index < len(active):
                raise InvalidInputError("Pick a stage of this card to run from")
            points = start_points(card.status, card.id, card.overrides, card.stages, steps, self._library, self._cut_root(batch), self._files_for(batch))
            if not points.allowed[stage_index]:
                raise StateError(points.reasons[stage_index])
            needs = self._replace_needs_confirm(card, steps, stage_index)
            parts = self._passes.children(card.id)
            limit = next((i for i, s in enumerate(active) if s.key == "limit_length"), None)
            if parts and limit is not None and stage_index <= limit:  # a run through the limit stage makes the split again, so the part cards change too
                part_needs = self._part_cards_need_confirm(parts, steps)  # always checked, so a running part card is refused even when the card asks too
                needs = needs or part_needs
            if needs and not confirm:
                raise StateError(needs)
            # the export record stays: the Post-iz stage decides from the newest record whether to replace, upload or post
            overrides = {stage: {name: value for name, value in setting.items() if not (stage == "postiz_export" and name == "choice")} for stage, setting in card.overrides.items()}
            if cut_id is not None:
                kept = archived_cut(output_paths(batch, card.id, card.number)[0], cut_id, self._files_for(batch))
                if kept is None:
                    raise StateError("That cut is no longer kept, so it cannot be restored")
                recipe = kept["recipe"]
                if recipe is None:
                    raise StateError("That cut was made before its trims were saved, so it cannot be restored with them. Set the trims by hand and repost")
                overrides[ROLLBACK] = {"cut_id": cut_id}
                overrides["apply_trims"] = {**overrides.get("apply_trims", {}), "trims": recipe["trims"]}
                overrides["scan_folder"] = {**overrides.get("scan_folder", {}), "source": recipe["source"]}
            if source is not None:
                overrides["scan_folder"] = {**overrides.get("scan_folder", {}), "source": source}
            updated = self._passes.update(pass_id, only_if_status=card.status, status="queued", resume_at=stage_index, stage_index=stage_index, stage_key="",
                                          blocked_reason=None, blocked_choices=[], blocked_items=[], error=None, overrides=overrides,
                                          stages=[row.model_dump(mode="json") for row in card.stages[:stage_index]])
            if updated is None:
                raise StateError("The card changed while you acted on it. Try again")
            return updated

    def _export_stages_waiting(self, card: Pass) -> int | None:
        """Where a held card resumes: the first enabled stage it has not run, when only export stages are left."""
        active = [s for s in card.steps_used if s.enabled]
        reached = len(card.stages)
        if reached >= len(active) or not all(self._library.known(s.key) and getattr(self._library.registry.get(s.key), "export", False) for s in active[reached:]):
            return None
        return reached

    def approve(self, pass_id: int, confirm: bool = False) -> StageHandoff:
        with self._lock:
            current = self._need_pass(pass_id)
            self._need_newest(current)
            if current.status != "review" or current.output is None:
                raise StateError("Only a pass that is ready to review can be approved")
            waiting = self._export_stages_waiting(current)
            if waiting is not None:
                needs = self._replace_needs_confirm(current, current.steps_used or self._steps_now(self._need_batch(current.batch_id)), waiting)
                if needs and not confirm:
                    raise StateError(needs)
            if waiting is None:
                if self._passes.update(pass_id, only_if_status="review", status="approved") is None:
                    raise StateError("The pass changed while you were approving it")
            else:  # the card stopped before its export stages: approving runs them, and the card is approved when they finish
                if self._passes.update(pass_id, only_if_status="review", status="queued", resume_at=waiting, stage_index=waiting, stage_key="", error=None) is None:
                    raise StateError("The pass changed while you were approving it")
        folder = os.path.dirname(current.output.path)
        clip = HandoffClip(name=os.path.basename(current.output.path), size_bytes=current.output.size_bytes)
        return StageHandoff(run_id=pass_id, stage="production", folders=[HandoffFolder(path=folder, clips=[clip])])

    def detail(self, batch_id: int) -> tuple[Batch, list[Pass]]:
        """The batch and the cards of its newest run."""
        batch = self._need_batch(batch_id)
        latest = self._runs.latest(batch_id)
        return batch, self._passes.for_run(latest.id) if latest else []

    def logs(self, pass_id: int, kind: LogKind) -> list[str]:
        self._need_pass(pass_id)
        return self._logs.for_pass(pass_id, kind)

    def log_entries(self, pass_id: int, kind: LogKind) -> list[tuple[str, str]]:
        self._need_pass(pass_id)
        return self._logs.entries(pass_id, kind)

    def worker_removed(self, worker_id: str, name: str) -> None:
        """Called as a worker is deleted. A batch that processes on it keeps its folders on the NAS, so it switches to Fallback order.
        A normal batch's folders are on the worker itself: it is left pointing there, so its cards never run on another
        machine's folders, and its watch is turned off. Either way each of its cards' logs says what happened."""
        with self._lock:
            for batch in self._batches.list():
                if batch.run_on != worker_id:
                    continue
                if batch.mode == PROCESS_ON_WORKER_MODE:
                    self._keep_old_worker(batch.id, worker_id)
                    self._batches.update(batch.id, run_on=FALLBACK)
                    note = f"Worker '{name}' was deleted. This batch switched to Fallback order."
                else:
                    self._batches.update(batch.id, watching=0)
                    note = f"Worker '{name}' was deleted. This batch's files are on it, so it was not switched to Fallback order and cannot run."
                for card in self._passes.for_batch(batch.id):
                    self._logs.add_note(card.id, self._now(), note)

    def _keep_old_worker(self, batch_id: int, worker_id: str) -> None:
        """Cards from before a card recorded its worker, as their batch leaves that worker: what they left behind is on it."""
        for card in self._passes.for_batch(batch_id):
            if not card.worker_id and (card.split_of is not None or card.started_at):
                self._passes.update(card.id, worker_id=worker_id)

    def update_batch(self, batch_id: int, name: str | None, output_root: str | None, auto_run: bool | None = None,
                     folder_template: str | None = None, pipeline_id: int | None = None, run_on: str | None = None,
                     watching: bool | None = None, watch_interval_minutes: int | None = None, watch_settle_minutes: int | None = None,
                     watch_max_per_check: int | None = None, input_folder: str | None = None) -> Batch:
        """Everything a batch is set up with changes at once. A new input folder starts the batch again on that folder, as Run again does, and needs no card to be waiting or running. The pipeline changes only while no card
        is waiting or running, and takes effect on the next run. A batch that processes on a worker can switch worker at any time (its folders stay on the NAS): cards that start afterwards use it, and part or resumed cards go back to the worker they started on. Any other batch stays on the worker it was created on. The output folder and folder name can change only while no card
        has a finished video, so every video that is kept can still be served from the folder it was made in."""
        with self._lock:
            batch = self._need_batch(batch_id)
            fields: dict[str, str] = {}
            if name is not None:
                name = name.strip()
                if not name or len(name) > 120 or any(ord(c) < 32 for c in name):
                    raise InvalidInputError("The batch needs a name of up to 120 characters")
                fields["name"] = name
            template = self._checked_template(folder_template) if folder_template is not None else None
            template_changes = template is not None and template != batch.folder_template
            root_changes = output_root is not None and output_root != batch.output_root
            if root_changes:
                try:
                    check_root(output_root, self._files_for(batch))
                except OutputFolderError as error:
                    raise InvalidInputError(str(error)) from error
                self._check_apart(batch.input_folder, output_root, self._files_for(batch))
            if root_changes or template_changes:
                if any(c.output is not None for c in self._passes.for_batch(batch_id)):
                    raise StateError("The output folder or folder name cannot change after a card has a finished video. Start a new batch for a new output folder")
            input_changes = input_folder is not None and input_folder != batch.input_folder
            folders: list[str] | None = None
            if input_changes:
                if not os.path.isabs(input_folder):
                    raise InvalidInputError("The input folder must be an absolute path")
                disk = self._files_for(batch)
                if not disk.isdir(input_folder):
                    raise InvalidInputError(f"The folder {input_folder} does not exist" + (" on the worker" if disk is not LOCAL_FILES else ""))
                self._check_apart(input_folder, output_root if output_root is not None else batch.output_root, disk)
                if any(c.status in ("queued", "running") for c in self._passes.for_batch(batch_id)):
                    raise StateError("This batch is waiting or running. Pause or stop it before changing its input folder")
                # worked out before anything is written, so a folder with nothing to run leaves the batch unchanged
                folders = self._batch_folders(batch.model_copy(update={"input_folder": input_folder}))
                fields["input_folder"] = input_folder
            worker_changes = run_on is not None and run_on != batch.run_on
            if worker_changes:
                if batch.mode != PROCESS_ON_WORKER_MODE:  # its folders are on that worker's disk
                    raise StateError("A batch stays on the worker it was created on. Start a new batch to run on another worker")
                self._require_switch(run_on)
                fields["run_on"] = run_on
            changes_how_it_runs = pipeline_id is not None and pipeline_id != batch.pipeline_id
            if changes_how_it_runs and any(c.status in ("queued", "running") for c in self._passes.for_batch(batch_id)):
                raise StateError("This batch is waiting or running. Pause or stop it before changing its pipeline")
            if pipeline_id is not None:
                self._usable(pipeline_id)
            if watching or any(v is not None for v in (watch_interval_minutes, watch_settle_minutes, watch_max_per_check)):
                self._check_watch(batch.ignore_subfolders or batch.folder_pattern is None, watch_interval_minutes, watch_settle_minutes, watch_max_per_check)
            if watching is not None:
                fields["watching"] = int(watching)
            for name, value in (("watch_interval_minutes", watch_interval_minutes), ("watch_settle_minutes", watch_settle_minutes), ("watch_max_per_check", watch_max_per_check)):
                if value is not None:
                    fields[name] = value
            if root_changes:
                fields["output_root"] = output_root
            if template_changes:
                fields["folder_template"] = template
            if auto_run is not None:
                fields["auto_run"] = int(auto_run)
                if auto_run:  # turning it on starts what is waiting
                    run = self._runs.latest(batch_id)
                    for card in self._passes.for_run(run.id) if run else []:
                        self._passes.update(card.id, only_if_status="held", status="queued")
            if worker_changes and batch.run_on not in (ANY, FALLBACK):
                self._keep_old_worker(batch_id, batch.run_on)
            if fields:
                self._batches.update(batch_id, **fields)
            if folders is not None:
                self._start_run(self._need_batch(batch_id), folders)
            if watching and not batch.watching and batch.folder_pattern is not None:  # from now on: what is there already is not the watch's to add
                self._skip_settled(self._need_batch(batch_id), self.scan_folders(files_run_on(batch.run_on, batch.mode), batch.input_folder, compile_pattern(batch.folder_pattern)))
            if pipeline_id is not None and pipeline_id != batch.pipeline_id:
                self._batches.set_pipeline(batch_id, pipeline_id)
            return self._need_batch(batch_id)

    def move_batch(self, batch_id: int, run_on: str, input_folder: str | None = None, output_root: str | None = None) -> Batch:
        """Moves a batch between a worker and the NAS, through the NAS. A normal batch becomes a process-on-worker batch on run_on:
        its clips and finished videos are copied to the NAS, to <output_root>/<batch folder>/source and <output_root>. A
        process-on-worker batch becomes a normal batch on the worker run_on: its clips and videos are copied to input_folder and
        output_root on that worker. Copies come first; the stored paths and the batch's mode change in one transaction; the
        source copies are removed only after it commits. A failure leaves the batch as it was."""
        with self._lock:
            self._move(batch_id, run_on, input_folder, output_root)
            return self._need_batch(batch_id)

    def plan_move(self, batch_id: int, run_on: str, input_folder: str | None = None, output_root: str | None = None) -> MovePlan:
        """What move_batch would copy: the file count, the bytes and the room needed. Refuses the same way, and copies nothing."""
        with self._lock:
            plan = self._move(batch_id, run_on, input_folder, output_root, dry_run=True)
            assert plan is not None
            return plan

    def _move(self, batch_id: int, run_on: str, input_folder: str | None, output_root: str | None, dry_run: bool = False) -> MovePlan | None:
        """The checks and the copies of a move; with dry_run, the checks and the plan only."""
        batch = self._need_batch(batch_id)
        cards = self._passes.for_batch(batch_id)
        if any(c.status in MOVE_BLOCKING_STATUSES for c in cards):
            raise StateError("This batch is waiting or running. Pause or stop it first")
        if run_on in (ANY, LOCAL_ID) or not self._workers.has(run_on):
            raise InvalidInputError("Choose a worker to move this batch to")
        if batch.mode == NORMAL_MODE:  # to the NAS, then on to run_on
            if not output_root or not os.path.isabs(output_root):
                raise InvalidInputError("The output folder on the NAS must be an absolute path")
            try:
                check_root(output_root, LOCAL_FILES)
            except OutputFolderError as error:
                raise InvalidInputError(str(error)) from error
            source = self._worker_named(batch.run_on)
            if source is None:
                raise InvalidInputError("This batch is not on a worker, so there is nothing to move from")
            new_input = nas_source_folder(output_root, batch)
            db_moves, outputs = to_nas_moves(batch, new_input, output_root)
            return move_batch_files(db=self._passes.db, update_batch=self._batches.update, batch=batch, cards=cards, direction=TO_NAS, worker=source,
                             clip_base=batch.input_folder, new_input=new_input, output_bases=outputs, db_moves=db_moves,
                             fields={"run_on": run_on, "mode": PROCESS_ON_WORKER_MODE, "input_folder": new_input, "output_root": output_root}, dry_run=dry_run)
        else:  # from the NAS to the chosen worker folders
            target = self._worker_named(run_on)
            if target is None:
                raise InvalidInputError(f"There is no worker called {run_on}")
            if not input_folder or not output_root or not os.path.isabs(input_folder) or not os.path.isabs(output_root):
                raise InvalidInputError("Choose the input and output folders on the worker, as absolute paths")
            disk = RemoteFiles(target)
            if not disk.isdir(input_folder):
                raise InvalidInputError(f"The folder {input_folder} does not exist on the worker")
            self._check_apart(input_folder, output_root, disk)
            try:
                check_root(output_root, disk)
            except OutputFolderError as error:
                raise InvalidInputError(str(error)) from error
            db_moves, outputs = to_worker_moves(batch, input_folder, output_root, self._final_root)
            return move_batch_files(db=self._passes.db, update_batch=self._batches.update, batch=batch, cards=cards, direction=TO_WORKER, worker=target,
                             clip_base=batch.input_folder, new_input=input_folder, output_bases=outputs, db_moves=db_moves,
                             fields={"run_on": run_on, "mode": NORMAL_MODE, "input_folder": input_folder, "output_root": output_root}, dry_run=dry_run)

    # ---- pause, resume, stop, rerun, delete: one card, one batch, or many at once
    def card_action(self, pass_id: int, action: str) -> str:
        with self._lock:
            card = self._need_pass(pass_id)
            self._need_newest(card)
            return self._apply(card, action)

    def run_card(self, pass_id: int, pipeline_id: int | None = None) -> Pass:
        """Run one card again from its first stage. A pipeline choice is kept on this card only; the batch and its other cards keep theirs."""
        with self._lock:
            card = self._need_pass(pass_id)
            self._need_newest(card)
            if card.status in ("queued", "running"):
                raise StateError("This card is waiting or running. Pause or stop it first")
            if pipeline_id is not None:
                self._usable(pipeline_id)
            elif card.pipeline_id is None and self._need_batch(card.batch_id).pipeline_id is None:
                raise InvalidInputError("Choose a pipeline for this card first")
            fields = dict(_FRESH, status="queued", **({"pipeline_id": pipeline_id} if pipeline_id is not None else {}))
            updated = self._passes.update(card.id, only_if_status=card.status, **fields)
            if updated is None:
                raise StateError("The card changed while you acted on it. Try again")
            return updated

    def batch_action(self, batch_id: int, action: str) -> str:
        with self._lock:
            self._need_batch(batch_id)
            if action == "rerun":
                self.run_again(batch_id, None)
                return "Started a new run"
            if action == "delete":
                self.delete_batches([batch_id])
                return "Deleted"
            latest = self._runs.latest(batch_id)
            cards = [c for c in (self._passes.for_run(latest.id) if latest else []) if action in _ACTS_ON.get(c.status, ())]
            if not cards:
                raise StateError(f"Nothing in this batch can be {_PAST[action]}")
            for card in cards:
                self._apply(card, action)
            return f"{_PAST[action].capitalize()} {len(cards)} {'card' if len(cards) == 1 else 'cards'}"

    def card_actions(self, pass_ids: list[int], action: str) -> list[ActionResult]:
        return [self._one(pass_id, lambda pid=pass_id: self.card_action(pid, action)) for pass_id in pass_ids]

    def batch_actions(self, batch_ids: list[int], action: str) -> list[ActionResult]:
        return [self._one(batch_id, lambda bid=batch_id: self.batch_action(bid, action)) for batch_id in batch_ids]

    @staticmethod
    def _one(item_id: int, act) -> ActionResult:  # noqa: ANN001
        try:
            return ActionResult(id=item_id, ok=True, message=act())
        except (NotFoundError, StateError, InvalidInputError) as problem:
            return ActionResult(id=item_id, ok=False, message=str(problem))

    def _apply(self, card: Pass, action: str) -> str:
        """Call with the lock held. A running card is changed here and its runner stops before its next stage."""
        status = card.status
        if action not in _ACTS_ON.get(status, ()) and action not in ("rerun", "delete"):
            raise StateError(f"A {status} card cannot be {_PAST[action]}")
        if action == "rerun":
            if status in ("queued", "running"):
                raise StateError("This card is already waiting or running. Pause or stop it first")
            updated = self._passes.update(card.id, only_if_status=status, status="queued", **_FRESH)
        elif action == "delete":
            if status == "running":
                raise StateError("A running card cannot be deleted. Stop it first")
            parts = self._passes.children(card.id)
            if any(part.status == "running" for part in parts):
                raise StateError("A part card of this card is running. Stop it first")
            for part in parts:  # the part cards of a split go with the card they were split from
                self._clear_output(part)
                self._passes.delete(part.id)
            self._clear_output(card)
            for gone in [*parts, card]:
                self._exports.forget_card(gone.id)  # a deleted card's Postiz records go with it: Postiz keeps its posts
            self._passes.delete(card.id)
            if card.split_of is not None and (original := self._passes.get(card.split_of)) is not None:
                # one part of the split is gone, so its first card is no longer labelled as part 1 of a whole split
                self._passes.update(original.id, part_number=None, part_count=None)
            if card.folder:  # the watch forgets the folder, so one made there again is picked up
                self._batches.unmark_seen(card.batch_id, card.folder)
            return "Deleted"
        elif action == "clear_output":
            self._clear_output(card)
            if self._passes.update(card.id, only_if_status=status, output=None) is None:
                raise StateError("The card changed while you acted on it. Try again")
            return "Output cleared"
        else:
            target = {"pause": "paused", "resume": "queued", "stop": "stopped"}[action]
            updated = self._passes.update(card.id, only_if_status=status, status=target)
        if updated is None:
            raise StateError("The card changed while you acted on it. Try again")
        return _PAST[action].capitalize()

    def delete_batches(self, batch_ids: list[int]) -> int:
        """Removes batches with their passes, logs and kept output folders. Refuses the whole request
        when any of them has a pass that is waiting or running, so nothing is half deleted."""
        with self._lock:
            for batch_id in batch_ids:
                self._need_batch(batch_id)
                if any(p.status in ("queued", "running") for p in self._passes.for_batch(batch_id)):
                    raise StateError("A batch that is waiting or running cannot be deleted. Wait for it to finish, then delete it")
            folders = [folder for batch_id in batch_ids for folder in self._output_folders(batch_id)]  # with the disk each is on, read before the rows go
            for batch_id in batch_ids:
                self._exports.forget_batch(batch_id)  # Postiz keeps its posts; the app forgets them
                self._batches.delete(batch_id)
                if self._proxies is not None:
                    self._proxies.remove_batch(batch_id)
                remove_batch_copies(self._final_root, batch_id)  # the NAS copy of the final video goes with the batch; the worker's goes with its folder below
            for batch_root, output_dir, disk in folders:  # the rows go first, so a folder problem cannot leave a half-deleted batch
                with contextlib.suppress(OSError, WorkerUnreachable):  # a worker that is away keeps its files for now
                    remove_inside(batch_root, output_dir, disk)
            return len(batch_ids)

    def _output_folders(self, batch_id: int) -> list[tuple[str, str, Files]]:
        batch = self._batches.get(batch_id)
        if batch is None:
            return []
        disk = self._files_for(batch)
        return [(batch.output_root, output_paths(batch, card.id, card.number)[0], disk) for card in self._passes.for_batch(batch_id)]

    def _clear_output(self, card: Pass) -> None:
        """Removes the card's kept result folder. Only that folder, and only inside an output folder this app made."""
        batch = self._batches.get(card.batch_id)
        if batch is None:
            return
        output_dir, _ = output_paths(batch, card.id, card.number)
        if self._final_root:
            shutil.rmtree(os.path.join(final_batch_dir(self._final_root, batch.id), f"pass-{card.number}"), ignore_errors=True)  # the card's final video on the NAS
        with contextlib.suppress(OSError, WorkerUnreachable):  # a worker that is away keeps its files for now
            remove_inside(batch.output_root, output_dir, self._files_for(batch))

    def _keeps_previous_cut(self, batch: Batch, card: Pass, bound: bool) -> bool:
        """Does the card keep an earlier cut? A worker's folders are asked only for a finished card, the only one with a cut to keep, and a worker that is away says no."""
        if not bound:
            return bool(archived_cuts(output_paths(batch, card.id, card.number)[0]))
        if card.status not in ("review", "approved"):
            return False
        with contextlib.suppress(OSError, WorkerUnreachable):
            return bool(archived_cuts(output_paths(batch, card.id, card.number)[0], self._files_for(batch)))
        return False

    def _split_origin_number(self, card: Pass) -> int | None:
        """The pass number of the card a part card was split from, or None for a card that was not split from another."""
        if card.split_of is None:
            return None
        origin = self._passes.get(card.split_of)
        return origin.number if origin is not None else None

    def cards(self) -> list[BatchCard]:
        """Every card of every batch's newest run, for the board."""
        waiting = [p.id for p in self._passes.queued()]
        cards = []
        for batch in reversed(self._batches.list()):
            run = self._runs.latest(batch.id)
            if run is None:
                continue  # a half-made batch must not break the whole board
            ref = self._pipelines.get_pipeline(batch.pipeline_id) if batch.pipeline_id is not None else None
            for latest in self._passes.for_run(run.id):
                steps = latest.steps_used or (ref.steps if ref else batch.steps)
                active = [s for s in steps if s.enabled]
                bound = self._preview_worker(batch) is not None  # the board does not call a worker for every card: a run checks the files itself
                points = start_points(latest.status, latest.id, latest.overrides, latest.stages, steps, self._library, self._cut_root(batch), ASSUME_PRESENT if bound else LOCAL_FILES)
                titles = [self._library.registry.get(s.key).title if self._library.known(s.key) else s.key for s in active]
                at_stage = latest.status in _WITH_STAGE and bool(latest.stage_key)
                cards.append(BatchCard(
                    batch_id=batch.id, pass_id=latest.id, folder=latest.folder, pipeline_id=batch.pipeline_id, run_on=batch.run_on, started_at=latest.started_at, name=batch.name, input_folder=batch.input_folder,
                    pipeline_name=ref.name if ref else None, pipeline=titles, pipeline_keys=[s.key for s in active], status=latest.status,
                    stage_title=titles[latest.stage_index] if at_stage and latest.stage_index < len(titles) else "",
                    stage_position=latest.stage_index + 1 if at_stage else (len(titles) if latest.status in ("review", "approved") else 0),
                    stage_count=len(titles), pass_number=latest.number,
                    queue_position=waiting.index(latest.id) if latest.id in waiting else None,
                    waiting_worker=latest.waiting_worker, waiting_reason=latest.waiting_reason,
                    blocked_reason=latest.blocked_reason, blocked_choices=latest.blocked_choices, blocked_items=latest.blocked_items, error=latest.error, output=latest.output,
                    can_resume_from=points.allowed, start_reasons=points.reasons, changed=points.changed, last_export=self._exports.for_card(latest.id),
                    has_previous_cut=self._keeps_previous_cut(batch, latest, bound),
                    split_of=latest.split_of, part_number=latest.part_number, part_count=latest.part_count,
                    split_of_pass_number=self._split_origin_number(latest),
                ))
        return cards

    def batch_list(self) -> list[BatchListItem]:
        """Every batch with the status of its newest run, for the batch list."""
        items = []
        for batch in reversed(self._batches.list()):
            run = self._runs.latest(batch.id)
            cards = self._passes.for_run(run.id) if run else []
            ref = self._pipelines.get_pipeline(batch.pipeline_id) if batch.pipeline_id is not None else None
            items.append(BatchListItem(
                id=batch.id, name=batch.name, input_folder=batch.input_folder, pipeline_name=ref.name if ref else None,
                run_number=run.number if run else None, run_at=run.created_at if run else None, folder_count=len(cards),
                approved_count=sum(c.status == "approved" for c in cards), failed_count=sum(c.status == "failed" for c in cards),
                status=_batch_status(cards), watching=batch.watching, watch_line=_watch_line(batch) if batch.watching else None,
            ))
        return items

    def _require_valid(self, steps: list[StageStep]) -> None:
        errors = self.check_pipeline(steps)
        if errors:
            raise InvalidInputError(". ".join(errors))

    def _need_batch(self, batch_id: int) -> Batch:
        batch = self._batches.get(batch_id)
        if batch is None:
            raise NotFoundError(f"There is no batch {batch_id}")
        return batch

    def _need_pass(self, pass_id: int) -> Pass:
        found = self._passes.get(pass_id)
        if found is None:
            raise NotFoundError(f"There is no pass {pass_id}")
        return found

    def _need_newest(self, current: Pass) -> None:
        latest = self._runs.latest(current.batch_id)
        if latest is None or current.run_id != latest.id:
            raise StateError("A newer run exists for this batch. Act on the newest run")


def _watch_line(batch: Batch) -> str:
    """How a batch's watch is doing, in a few words."""
    if batch.watch_last_error:
        return f"Watching · problem: {batch.watch_last_error}"
    if batch.watch_waiting:
        names = ", ".join(os.path.basename(path.rstrip(os.sep)) for path in batch.watch_waiting[:2]) + (f" and {len(batch.watch_waiting) - 2} more" if len(batch.watch_waiting) > 2 else "")
        return f"Watching · waiting for {names} to settle"
    if batch.watch_last_checked_at is None:
        return "Watching · not checked yet"
    return f"Watching · checks every {batch.watch_interval_minutes} min"


def _batch_status(cards: list[Pass]) -> str:
    """Derived from the cards of the newest run: approved when all are, failed when any is, then the busiest stage."""
    if not cards:
        return "empty"
    statuses = {c.status for c in cards}
    if statuses == {"approved"}:
        return "approved"
    if "failed" in statuses:
        return "failed"
    if "running" in statuses:
        return "running"
    if "queued" in statuses:
        return "queued"
    if "held" in statuses:
        return "held"
    if "paused" in statuses:
        return "paused"
    if "stopped" in statuses:
        return "stopped"
    return "review"
