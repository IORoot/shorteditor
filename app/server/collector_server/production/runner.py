from __future__ import annotations

import contextlib
import copy
import json
import os
import posixpath
import re
import shutil
import traceback
from collections.abc import Callable

from collector_server.shared.ffmpeg import FfmpegError, FfmpegRunner
from .log_sink import LogSink
from .models import NORMAL_MODE, Batch, Pass
from .cleanup import CleanupLedger, MemoryCleanups, remove_or_owe, settle_owed
from .final_copy import fetch_file, final_video_path
from .output_paths import OutputFolderError, claim_root, output_paths, remove_inside
from .pieces import Piece, PiecesData, VideoData
from .registry import StageRegistry
from .repositories import BatchRepository, LogRepository, PassRepository
from collector_server.shared.pipeline import PipelineSource
from collector_server.shared.templates import TemplateLibrary

from .postiz_client import PostizClient
from .process_on_worker import INPUT_FOLDER, SCRATCH_ROOT, copy_clips_in, copy_video_back, finished_stages, is_process_on_worker, scratch_paths, split_still_needs_copies
from .stage_api import DEFAULT_AI_MODEL, BlockedError, ExportStore, StageContext, StageError, StageStep
from .stage_details import describe
from .start_points import nas_copy_saved, output_problem, recorded_choices, saved_fingerprint
from .stages import cut_versions
from .ai_detect_log import ai_detect_entry
from .ai_proxy import AiProxies
from .stages.postiz_export import cut_of
from .worker_store import ANY, LOCAL_ID
from .validation import build_settings, validate_pipeline
from .proxy_cache import ProxyCache
from collector_server.shared.worker import FALLBACK, LocalWorker, Stopped, Worker, WorkerUnreachable, stop_when
from collector_server.shared.worker_files import LOCAL_FILES, Files, RemoteFiles

_FFMPEG_BATCH = 50
_FFMPEG_LINES_KEPT = 3000
OWNER_MARKER = ".short-editor-pass"  # written into a pass's result folder: which pass made it
STAGE_FILES = ".stage-files"  # hidden folder in the result folder: videos a later stage reads, kept for the latest run only
ROLLBACK = "rollback"  # card overrides key: a one-run rollback to the previous cut, set by the repost flow
PREVIOUS_CUT = "previous-cut"  # a cut kept before cuts were a list: moved into the cuts folder when the card next re-cuts
CUT_RECIPE = "cut-recipe.json"  # the cut the card uses now: its id, the trims and source it was made from, kept beside the cut in the hidden folder
PREVIOUS_RECIPE = "previous-cut-recipe.json"  # the recipe of a kept cut from before cuts were a list
CUTS = "cuts"  # hidden folder in the stage-files folder: each earlier cut as cut-<id>.<ext`>, with its recipe as cut-<id>.json
HELD_CUT = "held-cut"  # a cut moved aside in the work folder while the result folder is cleared
KEPT_CUTS = 10  # earlier cuts a card keeps; the oldest is dropped when a re-cut would keep more


def _cut_folder(output_dir: str) -> str:
    return os.path.join(output_dir, STAGE_FILES, CUTS)


def _read_json(path: str, files: Files = LOCAL_FILES) -> dict | None:
    try:
        return json.loads(files.read_text(path))
    except (OSError, ValueError):
        return None


def current_cut_id(output_dir: str, files: Files = LOCAL_FILES) -> int | None:
    """The id of the cut the card uses now, or None when it was made before ids were kept."""
    value = (_read_json(os.path.join(output_dir, STAGE_FILES, CUT_RECIPE), files) or {}).get("id")
    return value if isinstance(value, int) else None


def current_cut_recipe(output_dir: str, files: Files = LOCAL_FILES) -> dict | None:
    """The id, trims and source of the cut the card uses now, or None when its recipe was not saved."""
    return _read_json(os.path.join(output_dir, STAGE_FILES, CUT_RECIPE), files)


def _stored_cuts(output_dir: str, files: Files = LOCAL_FILES) -> list[dict]:
    folder = _cut_folder(output_dir)
    if not files.isdir(folder):
        return []
    cuts = []
    for name in files.listdir(folder):
        found = re.fullmatch(r"cut-(\d+)\.(?!json$)[^.]+", name)  # the video, not its recipe
        if found:
            cut_id = int(found.group(1))
            cuts.append({"id": cut_id, "path": os.path.join(folder, name), "recipe": _read_json(os.path.join(folder, f"cut-{cut_id}.json"), files)})
    return sorted(cuts, key=lambda cut: cut["id"], reverse=True)


def _next_cut_id(output_dir: str, files: Files = LOCAL_FILES) -> int:
    return max([cut["id"] for cut in _stored_cuts(output_dir, files)] + [current_cut_id(output_dir, files) or 0]) + 1


def _adopt_legacy_cut(output_dir: str, files: Files = LOCAL_FILES) -> None:
    """Moves a cut kept under the old single-slot name into the cuts folder, so it is listed like the others."""
    folder = os.path.join(output_dir, STAGE_FILES)
    if not files.isdir(folder):
        return
    name = next((n for n in files.listdir(folder) if n.startswith(PREVIOUS_CUT + ".")), None)
    if name is None:
        return
    _store_cut(output_dir, os.path.join(folder, name), os.path.join(folder, PREVIOUS_RECIPE), _next_cut_id(output_dir, files), files)


def archived_cuts(output_dir: str, files: Files = LOCAL_FILES) -> list[dict]:
    """The earlier cuts the card keeps, newest first, each with its id, path and recipe (None when it was made before recipes were saved)."""
    _adopt_legacy_cut(output_dir, files)
    return _stored_cuts(output_dir, files)


def archived_cut(output_dir: str, cut_id: int, files: Files = LOCAL_FILES) -> dict | None:
    return next((cut for cut in archived_cuts(output_dir, files) if cut["id"] == cut_id), None)


def _store_cut(output_dir: str, path: str, recipe_path: str, cut_id: int, files: Files = LOCAL_FILES) -> None:
    """Moves a cut and its recipe into the cuts folder under its id, then drops the oldest cuts beyond KEPT_CUTS."""
    folder = _cut_folder(output_dir)
    files.makedirs(folder)
    files.replace(path, os.path.join(folder, f"cut-{cut_id}{os.path.splitext(path)[1]}"))
    if files.isfile(recipe_path):
        files.replace(recipe_path, os.path.join(folder, f"cut-{cut_id}.json"))
    for cut in _stored_cuts(output_dir, files)[KEPT_CUTS:]:
        _drop_cut(output_dir, cut["id"], files)


def _drop_cut(output_dir: str, cut_id: int, files: Files = LOCAL_FILES) -> None:
    folder = _cut_folder(output_dir)
    for name in (f"cut-{cut_id}.json",) + tuple(os.path.basename(c["path"]) for c in _stored_cuts(output_dir, files) if c["id"] == cut_id):
        files.remove(os.path.join(folder, name))  # a file already gone is not an error


def _move_recipe(src_dir: str, src_name: str, dst_name: str, dest_dir: str | None = None, files: Files = LOCAL_FILES) -> None:
    """Moves a cut's recipe with the cut. A cut without one leaves no recipe behind."""
    source = os.path.join(src_dir, src_name)
    if files.isfile(source):
        files.replace(source, os.path.join(dest_dir or src_dir, dst_name))


def _read_owner(folder: str, files: Files = LOCAL_FILES) -> str | None:
    try:
        return files.read_text(os.path.join(folder, OWNER_MARKER))
    except OSError:
        return None


TRIMS_STEP = "apply_trims"


def with_trims_step(steps: list[StageStep]) -> list[StageStep]:
    """A pass always applies the card's own trims before Join, even when its pipeline does not list the step."""
    if any(step.key == TRIMS_STEP for step in steps):
        return steps
    at = next((i for i, step in enumerate(steps) if step.key == "join_pieces"), None)
    if at is None:
        return steps
    return [*steps[:at], StageStep(key=TRIMS_STEP), *steps[at:]]


class _Cancelled(Exception):
    """The card was paused, stopped or deleted while it ran. Its half-made files are removed; its status is already set."""


class _Held(Exception):
    """An export stage that needs approval is next. The card waits in Review with the video made so far."""

    def __init__(self, video: VideoData, title: str) -> None:
        self.video, self.title = video, title


_ONE_RUN = ("resend", "use_stored_once", "cut_id")


def _cut_index(plan: list) -> int | None:
    """The index in the plan of the stage that makes the cut: the last stage that outputs a video and is not an export."""
    return max((index for index, (_, stage, _) in enumerate(plan) if not getattr(stage, "export", False) and "video" in getattr(stage, "transitions", {}).values()), default=None)


def _part_overrides(overrides: dict) -> dict:
    """A part card's choices: this card's, except those that were for one run only (a send again, a chosen version, a rollback,
    picks, and a Post-iz choice)."""
    kept = {}
    for stage, setting in overrides.items():
        if stage == ROLLBACK or "picks" in setting:
            continue
        setting = {name: value for name, value in setting.items() if name not in _ONE_RUN and not (stage == "postiz_export" and name == "choice")}
        if setting:
            kept[stage] = setting
    return kept


def _card_settings(stage, settings, part_number: int | None):  # noqa: ANN001
    """The settings this card runs a stage with. A stage that keeps a section for later parts picks it here; others use their settings as they are."""
    chooser = getattr(stage, "settings_for_part", None)
    return chooser(settings, part_number) if chooser is not None else settings


def _tied_to_worker(batch: Batch) -> bool:
    """Whether the batch's Run on names one worker, rather than This computer or Any."""
    return batch.run_on not in (ANY, LOCAL_ID)


def files_on_worker(batch: Batch) -> bool:
    """Where a batch's files live: on its worker's disk when the batch is a normal batch tied to one, otherwise on this computer's.
    A process_on_worker batch keeps its folders on the NAS; only its rendering is on the worker."""
    return not is_process_on_worker(batch) and _tied_to_worker(batch)


def renders_on_worker(batch: Batch) -> bool:
    """Which worker does the rendering. A batch tied to a worker renders there; a batch on this computer renders here."""
    return _tied_to_worker(batch)


def on_this_computer(batch: Batch, local: bool) -> Batch:
    """A process-on-worker batch's card running on This computer (the end of the fallback order) is an ordinary local card: its
    folders are on this disk, so nothing is copied."""
    if local and (batch.run_on == FALLBACK or is_process_on_worker(batch)):
        return batch.model_copy(update={"mode": NORMAL_MODE, "run_on": LOCAL_ID})
    return batch


class PassRunner:
    def __init__(self, batches: BatchRepository, passes: PassRepository, logs: LogRepository, registry: StageRegistry, pipelines: PipelineSource,
                 now: Callable[[], str], ai_key: Callable[[], str | None] = lambda: None,
                 ai_model: Callable[[], str] = lambda: DEFAULT_AI_MODEL, postiz: Callable[[], PostizClient | None] = lambda: None,
                 exports: ExportStore | None = None, final_root: str | None = None, cleanups: CleanupLedger | None = None,
                 worker_scratch: str = SCRATCH_ROOT, proxies: ProxyCache | None = None, templates: TemplateLibrary | None = None) -> None:
        self._cleanups: CleanupLedger = cleanups if cleanups is not None else MemoryCleanups()  # part-written folders a disk that was away could not give up
        self._final_root = final_root  # the NAS folder a worker batch's final video is copied into; None leaves it on the worker
        self._worker_scratch = worker_scratch  # where a process_on_worker card keeps its copies on a worker with no work folder of its own
        self._batches, self._passes, self._logs, self._registry, self._pipelines, self._now = batches, passes, logs, registry, pipelines, now
        self._ai_key = ai_key  # read at the start of each pass, so a key saved in Settings is used by the next pass
        self._ai_model = ai_model
        self._postiz, self._exports = postiz, exports
        self._proxies = proxies  # the kept AI proxies of the Detect action's proxy mode
        self._templates = templates  # the overlay library the Template stage draws from

    def run(self, pass_id: int, worker: Worker) -> None:
        waiting = self._passes.get(pass_id)
        resume = waiting.resume_at if waiting is not None else None  # run again from this stage, with the video kept before it
        if resume is None and waiting is not None and waiting.split_of is not None:  # a part paused while it ran starts after its finished stages
            resume = finished_stages(waiting.stages) or None
        fresh = {} if resume else {"output": None, "stage_index": 0, "stages": []}  # a resumed run keeps what the earlier stages made
        claimed = self._passes.update(
            pass_id, only_if_status="queued", status="running", started_at=self._now(), finished_at=None,
            error=None, blocked_reason=None, blocked_choices=[], blocked_items=[], stage_key="", resume_at=None, waiting_worker=None, worker_id=worker.id, **fresh,
        )
        if claimed is None:
            return  # someone else took it, or it is not waiting any more
        if not resume:
            self._logs.clear(pass_id)  # a pass run again starts with a clean log
        pipeline = LogSink(self._logs, pass_id, "pipeline", self._now)  # every line at once: it is the live progress
        ffmpeg = LogSink(self._logs, pass_id, "ffmpeg", self._now, batch=_FFMPEG_BATCH, keep=_FFMPEG_LINES_KEPT)
        root = output_dir = work_dir = made_dir = card_folder = None
        files: Files = LOCAL_FILES  # the disk the batch's files are on: its worker's when the batch is tied to one
        disk = LOCAL_ID  # that disk's name, for a cleanup it is owed
        process = False
        try:
            batch = self._batches.get(claimed.batch_id)
            if batch is None:
                raise StageError("The batch no longer exists")
            batch = on_this_computer(batch, worker.id == LOCAL_ID)
            process = is_process_on_worker(batch)
            if process and claimed.split_of is not None and not resume:
                raise StageError("This part has no finished stage to start from. Run the first card of the split again")
            on_worker_files = files_on_worker(batch)  # where the files live: a normal worker batch's, never a process_on_worker batch's
            worker_side = on_worker_files or process  # this run's input, work and result folders are on the worker's disk
            files = RemoteFiles(worker) if worker_side else LOCAL_FILES
            disk = worker.id if worker_side else LOCAL_ID
            settle_owed(self._cleanups, disk, files)  # the worker is answering: what an earlier run could not remove goes now
            if on_worker_files and not self._final_root:
                raise StageError("The NAS folder for final videos is not set up, so this worker batch's video cannot be copied to the NAS")
            # a partial run uses the card's own copy of its stages; a run from the first stage uses the pipeline as it is now
            steps = claimed.steps_used if resume and claimed.steps_used else with_trims_step(self._steps_for(batch, claimed))
            self._passes.update(pass_id, steps_used=[step.model_dump() for step in steps])  # kept with the pass, whatever changes later
            if not resume:
                self._passes.update(pass_id, copy_times={})
            if process:  # the card works in its own scratch folder on the worker, laid out like a local batch's folders
                claimed = self._start_in_work_folder(claimed, batch, worker, files)
                root, card_folder = scratch_paths(batch, pass_id, claimed.work_folder)
                work_batch = batch.model_copy(update={"output_root": card_folder})
            else:
                root, work_batch = batch.output_root, batch
            output_dir, work_dir = output_paths(work_batch, pass_id, claimed.number)
            held_cut = None if resume else self._hold_previous_cut(waiting, output_dir, work_dir, files)  # a run from the first stage clears the result folder, so the cut moves aside first
            kept_nas = bool(resume) and waiting is not None and len(waiting.stages) >= resume and nas_copy_saved(waiting.stages[resume - 1])  # the final video is on the NAS: the result folder is not needed
            self._prepare(root, output_dir, work_dir, owner=f"{batch.id}:{pass_id}", files=files, keep_output=bool(resume) and not kept_nas)
            if held_cut:
                self._place_previous_cut(held_cut, output_dir, files)
            made_dir = output_dir  # only now is the result folder this run's own
            input_folder = claimed.folder or batch.input_folder
            if process and claimed.split_of is not None:  # a part renders from its first card's clips, which stay on the worker until the last part ends
                input_folder = posixpath.join(scratch_paths(batch, claimed.split_of, claimed.work_folder)[1], INPUT_FOLDER)
                if not files.isdir(input_folder):
                    raise StageError("The clips of this video are no longer on the worker, so this part cannot run. Run the first card of the split again")
            elif process:  # the whole source clips go to the worker first; the pipeline reads only those copies
                input_folder = posixpath.join(card_folder, INPUT_FOLDER)
                with self._stops_with(pass_id), self._timed_copy(pass_id, "to"):
                    copy_clips_in(worker, claimed.folder or batch.input_folder, input_folder, pipeline)
            ctx = StageContext(input_folder, work_dir, output_dir, FfmpegRunner(worker, ffmpeg), pipeline, local_ffmpeg=None if renders_on_worker(batch) else FfmpegRunner(LocalWorker(), ffmpeg), scan_worker=worker if worker_side else None, files=files, cache_root=cut_versions.store_root(self._final_root if on_worker_files else batch.output_root), cache_scope=worker.id if worker_side else "", ai_key=self._ai_key(), ai_model=self._ai_model(),
                             exports=self._exports, postiz=self._postiz, card_id=claimed.id,
                             labels={"name": batch.name, "id": str(batch.id), "date": self._now()[:10], "part": str(claimed.part_number or 1), "parts": str(claimed.part_count or 1)},
                             overrides=claimed.overrides, source_path=os.path.relpath(claimed.folder or batch.input_folder, batch.input_folder).replace(os.sep, "/"), part_number=claimed.part_number, first_card_id=claimed.split_of,
                             ai_proxies=None if self._proxies is None else AiProxies(self._proxies, batch.id, worker if worker_side else LocalWorker()),
                             templates=self._templates)
            if process:  # the final video is copied back to the NAS, then the worker's copies are removed
                copier = lambda found: self._copy_back(batch, claimed, found, worker, pipeline)  # noqa: E731
            else:
                copier = (lambda found: self._copy_final(batch, claimed, found, worker, files, pipeline)) if on_worker_files else None
            with self._stops_with(pass_id):
                video = self._execute(claimed, steps, ctx, resume or 0, copier)
            exported = any(step.enabled and getattr(self._registry.get(step.key), "export", False) for step in steps)
            if not self._finish(pass_id, "approved" if exported else "review", pipeline, output=video):  # a card that went through an export stage is approved
                self._discard(root, made_dir, files, disk, claimed.batch_id)  # changed while it ran: the result is not valid, so it is not kept
        except _Held as held:
            pipeline(f"Ready for approval: {held.title} runs when you approve the card")
            self._finish(pass_id, "review", pipeline, output=held.video)
        except (_Cancelled, Stopped):
            if self._passes.get(pass_id) is not None:  # a deleted card has no log left to write to
                pipeline("Stopped: the card was paused, stopped or deleted while it ran")
            self._discard_if_deleted(pass_id, root, made_dir, files, disk, claimed.batch_id)
        except BlockedError as blocked:
            pipeline(f"Blocked: {blocked.reason}")
            self._discard_if_deleted(pass_id, root, made_dir, files, disk, claimed.batch_id)
            self._finish(pass_id, "blocked", pipeline, blocked_reason=blocked.reason, blocked_choices=blocked.choices, blocked_items=blocked.items, finished_at=None)
        except WorkerUnreachable as away:  # the worker cannot be reached: the card waits, it does not fail
            pipeline(f"Waiting for the worker: {away}")
            self._discard_if_deleted(pass_id, root, made_dir, files, disk, claimed.batch_id)
            self._wait_for_worker(pass_id, worker.id, whole_card=process and claimed.split_of is None)
        except FfmpegError as error:
            pipeline(f"Failed: {error}")
            self._discard_if_deleted(pass_id, root, made_dir, files, disk, claimed.batch_id)
            self._finish(pass_id, "failed", pipeline, error=f"FFmpeg stopped (code {error.code}). The log has the details.")
        except StageError as error:
            pipeline(f"Failed: {error}")
            self._discard_if_deleted(pass_id, root, made_dir, files, disk, claimed.batch_id)
            self._finish(pass_id, "failed", pipeline, error=str(error))
        except Exception as error:  # noqa: BLE001 - anything else is a bug; keep it in the log, not on screen
            for line in traceback.format_exc().splitlines():
                pipeline(line)
            self._discard_if_deleted(pass_id, root, made_dir, files, disk, claimed.batch_id)
            self._finish(pass_id, "failed", pipeline, error=f"Something went wrong: {type(error).__name__}")
        finally:
            if root and process:
                self._release_copies(batch, claimed, root, card_folder, disk, files)  # a worker that went away is owed the cleanup
            elif root:
                remove_or_owe(self._cleanups, disk, root, card_folder or work_dir, files, claimed.batch_id)  # a worker that went away is owed the cleanup; a card's scratch folder goes whole
            with contextlib.suppress(Exception):  # a log that cannot be written must not hide the result
                pipeline.flush()
                ffmpeg.flush()

    def _write_ai_calls(self, pass_id: int, ctx: StageContext) -> None:
        """Writes the model calls the stage made since the last write, one AI detect entry each, then forgets them so none is written twice."""
        if not ctx.ai_calls:
            return
        rows = [(self._now(), ai_detect_entry(call)) for call in ctx.ai_calls]
        ctx.ai_calls.clear()
        self._logs.add_many(pass_id, "ai_detect", rows)

    @contextlib.contextmanager
    def _timed_copy(self, pass_id: int, way: str):  # noqa: ANN202
        """Records when a copy to or from the worker starts and ends, for the timer the card's pipeline shows."""
        def record(**time: str) -> None:
            card = self._passes.get(pass_id)
            if card is not None:
                times = {name: value.model_dump() for name, value in card.copy_times.items()}
                self._passes.update(pass_id, copy_times={**times, way: time})

        started = self._now()
        record(started_at=started)
        yield
        record(started_at=started, finished_at=self._now())

    def _stops_with(self, pass_id: int):  # noqa: ANN202
        """Kills what the card is running as soon as it is paused, stopped or deleted, not only between stages."""
        def gone() -> bool:
            card = self._passes.get(pass_id)
            return card is None or card.status != "running"

        return stop_when(gone)

    def _start_in_work_folder(self, card: Pass, batch: Batch, worker: Worker, files: Files) -> Pass:
        """Records the work folder a process_on_worker card uses, when it starts, so a later change in Settings does not move it.
        A part uses its first card's, where the clips it renders from are; a split made before cards recorded a folder used the default."""
        if card.split_of is not None:
            first = self._passes.get(card.split_of)
            folder = (first.work_folder if first is not None else "") or self._worker_scratch
        else:
            folder = getattr(worker, "work_folder", None) or self._worker_scratch
        if not posixpath.isabs(folder):
            raise StageError(f"The worker's work folder must be a full path starting with /, not {folder}. Change it in Settings")
        if card.split_of is None:  # a split run again in a new folder leaves its clips and part folders in the old one
            for old in (card, *self._passes.children(card.id)):
                previous = old.work_folder or self._worker_scratch
                if previous != folder:
                    root, card_folder = scratch_paths(batch, old.id, previous)
                    remove_or_owe(self._cleanups, worker.id, root, card_folder, files, card.batch_id)
        return self._passes.update(card.id, work_folder=folder)

    @staticmethod
    def _prepare(root: str, output_dir: str, work_dir: str, owner: str, files: Files = LOCAL_FILES, keep_output: bool = False) -> None:
        try:
            claim_root(root, files)  # refuses a folder that holds someone else's files
            if keep_output:  # a run from a later stage uses the video already in this folder
                if _read_owner(output_dir, files) != owner:
                    raise StageError("The result folder of the earlier stages is gone. Run the whole card again")
                remove_inside(root, work_dir, files)  # the interrupted stage left part-written files here; it starts again from nothing
                files.makedirs(work_dir)
                return
            if files.isdir(output_dir) and files.listdir(output_dir):
                # A re-run of this pass reuses its own folder and replaces what it kept. A folder that
                # this pass did not make (for example from before a database reset started the ids again)
                # is never wiped.
                if _read_owner(output_dir, files) != owner:
                    raise StageError(f"{output_dir} already holds files from an earlier run")
                remove_inside(root, output_dir, files)  # only inside the claimed output folder
            files.makedirs(output_dir)
            files.write_text(os.path.join(output_dir, OWNER_MARKER), owner)
            files.makedirs(work_dir)
        except (OutputFolderError, OSError) as error:
            raise StageError(f"Cannot write to the output folder: {getattr(error, 'strerror', None) or error}") from error

    def _discard(self, root: str | None, output_dir: str | None, files: Files, disk: str, batch_id: int) -> None:
        """Remove a pass's result folder. Used only when its result is not valid. A worker that cannot be reached is owed the cleanup."""
        if root:
            remove_or_owe(self._cleanups, disk, root, output_dir, files, batch_id)

    def _discard_if_deleted(self, pass_id: int, root: str | None, output_dir: str | None, files: Files, disk: str, batch_id: int) -> None:
        """A pass that stopped keeps its result folder, so the video can be inspected and its stages need not run again.
        Only a deleted card's folder goes; the card's own delete also clears it."""
        if self._passes.get(pass_id) is None:
            self._discard(root, output_dir, files, disk, batch_id)

    def _finish(self, pass_id: int, status: str, pipeline: LogSink, **fields) -> bool:  # noqa: ANN003
        saved = self._passes.update(pass_id, only_if_status="running", status=status, **{"finished_at": self._now(), **fields})
        if saved is None:
            pipeline("Result not saved: the pass was changed while it ran")
        return saved is not None

    def _card_folders(self, batch: Batch, card_id: int, number: int, work_folder: str) -> tuple[str, str, str]:
        """A card's folders: the root they are removed within, its result folder and its work folder. A process_on_worker card's are
        in its scratch folder on the worker, in the layout a local batch uses; any other card's are in the batch's output folder."""
        if is_process_on_worker(batch):
            root, card_folder = scratch_paths(batch, card_id, work_folder or self._worker_scratch)
            output_dir, work_dir = output_paths(batch.model_copy(update={"output_root": card_folder}), card_id, number)
            return root, output_dir, work_dir
        output_dir, work_dir = output_paths(batch, card_id, number)
        return batch.output_root, output_dir, work_dir

    def _release_copies(self, batch: Batch, card: Pass, root: str, card_folder: str, disk: str, files: Files) -> None:
        """When a process_on_worker card ends, its own worker folder goes. The first card's clips stay while a card of its split still
        needs them, and go with the last card of the split to end, or when the split is abandoned."""
        split_id = card.split_of if card.split_of is not None else card.id
        if split_still_needs_copies(self._passes, split_id, self._now()):
            if card.split_of is None:  # the first card keeps only its clips; its own intermediates go now
                try:
                    names = files.listdir(card_folder)
                except (OSError, WorkerUnreachable):
                    names = []  # the folder is removed when the split ends
                for name in names:
                    if name != INPUT_FOLDER:
                        remove_or_owe(self._cleanups, disk, root, posixpath.join(card_folder, name), files, card.batch_id)
        else:
            remove_or_owe(self._cleanups, disk, root, scratch_paths(batch, split_id, card.work_folder or self._worker_scratch)[1], files, card.batch_id)
        if card.split_of is not None:
            remove_or_owe(self._cleanups, disk, root, card_folder, files, card.batch_id)

    def _copy_final(self, batch: Batch, card: Pass, video: VideoData, worker: Worker, files: Files, pipeline: LogSink) -> VideoData:
        """Copies the finished video from the worker into the NAS data folder and checks it against the worker's file size.
        The worker keeps its own copy. A copy of the wrong size is removed and fails the card, so it is not marked done."""
        try:
            expected = files.size(video.path)
        except OSError as error:
            raise StageError(f"The final video cannot be read on the worker: {getattr(error, 'strerror', None) or error}") from error
        target = final_video_path(self._final_root or "", batch.id, card.number, os.path.basename(video.path))
        pipeline("Copying the final video to the NAS")
        shutil.rmtree(os.path.dirname(target), ignore_errors=True)  # an earlier run's copy, possibly under another name
        fetch_file(worker, video.path, target, expected)
        pipeline(f"Final video copied to the NAS ({expected} bytes)")
        return video.model_copy(update={"nas_path": target})

    def _copy_back(self, batch: Batch, card: Pass, video: VideoData, worker: Worker, pipeline: LogSink) -> VideoData:
        """A process_on_worker card's final video goes straight into the batch's output folder on the NAS, in the layout a local
        batch uses. It is checked against the worker's copy before it is accepted; the worker's copies are removed by the run."""
        folder = output_paths(batch, card.id, card.number)[0]
        self._claim_nas_folder(batch.output_root, folder, owner=f"{batch.id}:{card.id}")
        target = os.path.join(folder, os.path.basename(video.path))
        pipeline("Copying the final video to the NAS")
        with self._timed_copy(card.id, "back"):
            copy_video_back(worker, video.path, target, pipeline)
        return video.model_copy(update={"path": target, "nas_path": target})

    @staticmethod
    def _claim_nas_folder(root: str, folder: str, owner: str) -> None:
        """Readies a card's result folder on the NAS: an earlier copy by this card is replaced; another card's files are never removed."""
        try:
            claim_root(root)
            if LOCAL_FILES.isdir(folder) and LOCAL_FILES.listdir(folder):
                if _read_owner(folder) != owner:
                    raise StageError(f"{folder} already holds files from an earlier run")
                remove_inside(root, folder)
            LOCAL_FILES.makedirs(folder)
            LOCAL_FILES.write_text(os.path.join(folder, OWNER_MARKER), owner)
        except (OutputFolderError, OSError) as error:
            raise StageError(f"Cannot write to the output folder: {getattr(error, 'strerror', None) or error}") from error

    def _wait_for_worker(self, pass_id: int, worker_id: str, whole_card: bool = False) -> None:
        """Puts the card back in the queue, waiting for its worker. When the worker answers, the card starts again from the stage
        that failed; the stages before it keep their results. The stage that was running is dropped, so it runs in full.
        A worker lost during the final copy leaves every stage done, so only the copy is made again.
        A process_on_worker card's copies are removed from its worker, so it starts again from its first stage (whole_card)."""
        current = self._passes.get(pass_id)
        stages = [row.model_dump(mode="json") for row in current.stages] if current is not None else []
        if whole_card:
            stages = []
        elif stages and stages[-1]["status"] != "done":
            stages = stages[:-1]
        self._passes.update(pass_id, only_if_status="running", status="queued", stages=stages, resume_at=len(stages), waiting_worker=worker_id, error=None, finished_at=None)

    def _steps_for(self, batch: Batch, card: Pass) -> list[StageStep]:
        """A pipeline batch runs the pipeline's steps as they are when the pass starts. A card run on its own pipeline uses that one."""
        pipeline_id = card.pipeline_id if card.pipeline_id is not None else batch.pipeline_id
        if pipeline_id is None:
            return batch.steps
        ref = self._pipelines.get_pipeline(pipeline_id)
        if ref is None:
            raise StageError("The pipeline of this batch no longer exists")
        if not ref.enabled:
            raise StageError(f"Pipeline '{ref.name}' is off. Switch it on, then run again.")
        return ref.steps

    @staticmethod
    def _details(key: str, before, after, settings, ctx: StageContext) -> dict | None:  # noqa: ANN001
        """What a finished stage made, for the card's detail page. Never fails the pass: a probe that cannot read a file leaves it out."""
        try:
            details = describe(key, before, after, settings, ctx.ffmpeg)
            if details is not None and "clips" in ctx.stage_report:
                details["versions"] = ctx.stage_report["clips"]  # Detect action: the versions of each clip's cut points
            return details
        except WorkerUnreachable:
            raise  # the worker went away while the card was being read: the card waits, as for any stage
        except Exception:  # noqa: BLE001 - the details are a convenience; the result is already made
            ctx.log("Could not read the details of this stage")
            return None

    @staticmethod
    def _drop_stage_files(output_dir: str, from_index: int, files: Files = LOCAL_FILES) -> None:
        """A run from a stage replaces the in-between files of that stage and the ones after it; the files before it are kept."""
        folder = os.path.join(output_dir, STAGE_FILES)
        if not files.isdir(folder):
            return
        for name in files.listdir(folder):
            found = re.match(r"stage-(\d+)-", name)
            if found and int(found.group(1)) - 1 >= from_index:
                files.remove(os.path.join(folder, name))

    @staticmethod
    def _keep_previous_cut(current: Pass, plan: list, resume: int, output_dir: str, files: Files = LOCAL_FILES) -> None:
        """A run from a stage at or before the cut makes a new cut, so the old one is kept in the list of earlier cuts.
        A run from after the cut leaves the cut alone."""
        cut = _cut_index(plan)
        old = current.output.path if isinstance(current.output, VideoData) else None
        if cut is None or resume > cut or not old or not files.isfile(old):
            return
        if not os.path.abspath(old).startswith(os.path.abspath(output_dir) + os.sep):
            return  # only a cut this card made is kept
        folder = os.path.join(output_dir, STAGE_FILES)
        files.makedirs(folder)
        _store_cut(output_dir, old, os.path.join(folder, CUT_RECIPE), current_cut_id(output_dir, files) or _next_cut_id(output_dir, files), files)

    @staticmethod
    def _write_recipe(output_dir: str, cut: dict, cut_id: int | None = None, files: Files = LOCAL_FILES) -> None:
        """Saves the id, trims and source the cut was made from, beside it, so a rollback can restore them.
        A rollback passes the id of the cut it restores; a new cut gets the next id."""
        folder = os.path.join(output_dir, STAGE_FILES)
        files.makedirs(folder)
        files.write_text(os.path.join(folder, CUT_RECIPE), json.dumps({**cut, "id": cut_id if cut_id is not None else _next_cut_id(output_dir, files)}))

    @staticmethod
    def _hold_previous_cut(before: Pass | None, output_dir: str, work_dir: str, files: Files = LOCAL_FILES) -> str | None:
        """A run from the first stage (a source change, for one) clears the result folder. The card's cut moves to the work folder
        first, and _place_previous_cut puts it back among the kept cuts once the folder is ready."""
        old = before.output.path if before is not None and isinstance(before.output, VideoData) else None
        if not old or not files.isfile(old) or not os.path.abspath(old).startswith(os.path.abspath(output_dir) + os.sep):
            return None
        files.makedirs(work_dir)
        held = os.path.join(work_dir, HELD_CUT + os.path.splitext(old)[1])
        files.replace(old, held)
        _move_recipe(os.path.join(output_dir, STAGE_FILES), CUT_RECIPE, HELD_CUT + ".json", dest_dir=work_dir, files=files)
        return held

    @staticmethod
    def _place_previous_cut(held: str, output_dir: str, files: Files = LOCAL_FILES) -> None:
        recipe = os.path.join(os.path.dirname(held), HELD_CUT + ".json")
        cut_id = (_read_json(recipe, files) or {}).get("id")
        _store_cut(output_dir, held, recipe, cut_id if isinstance(cut_id, int) else _next_cut_id(output_dir, files), files)

    @staticmethod
    def _keep_video(video: VideoData, work_dir: str, output_dir: str, index: int, files: Files = LOCAL_FILES) -> VideoData:
        """A video left in the work folder is moved to the hidden stage-files folder, because the work folder is removed at the end of the run."""
        if os.path.dirname(os.path.abspath(video.path)) != os.path.abspath(work_dir):
            return video  # already kept, or the stage's input passed through
        folder = os.path.join(output_dir, STAGE_FILES)
        files.makedirs(folder)
        target = os.path.join(folder, f"stage-{index + 1:02d}-{os.path.basename(video.path)}")
        files.replace(video.path, target)
        return video.model_copy(update={"path": target})

    def _clear_postiz_choice(self, pass_id: int) -> None:
        latest = self._passes.get(pass_id)
        overrides = {stage: {name: value for name, value in setting.items() if not (stage == "postiz_export" and name == "choice")} for stage, setting in latest.overrides.items()}
        self._passes.update(pass_id, overrides={stage: setting for stage, setting in overrides.items() if setting})

    def _with_nas_copy(self, data: VideoData, stages: list[dict], pass_id: int, copier: Callable[[VideoData], VideoData] | None) -> VideoData:
        """A worker batch's video is copied to the NAS once, before an export stage reads it and before the card is done.
        The copy is saved with the last finished stage, so a run from a later stage does not copy it again."""
        if copier is None or (data.nas_path and os.path.isfile(data.nas_path)):
            return data
        data = copier(data)
        dumped = data.model_dump(mode="json")
        stages[-1].update(output=dumped, video=dumped)
        self._passes.update(pass_id, stages=stages)
        return data

    def _sync_part_cards(self, card: Pass, steps: list[StageStep], ctx: StageContext, stages: list[dict], index: int, parts: list[list[Piece]] | None) -> None:
        """Makes the cards of a split: one for each part after the first, each starting after the limit-length stage (at index) with its own
        part as that stage's output, so the earlier stages are not run again. The card keeps part 1. A split that runs again replaces its part
        cards in place, and a part card that is running keeps the split it started with. Parts that no longer exist are removed.
        A run that does not split removes the part cards and the labels."""
        if parts and card.split_of is not None:
            raise StageError("This part is longer than the limit now, so it would split again. Run the first card of the split to split the video again")
        existing = {child.part_number: child for child in self._passes.children(card.id)}
        if not parts and not existing and card.part_count is None:
            return  # a video that was never split: nothing to do
        batch = self._batches.get(card.batch_id)
        if batch is None:
            raise StageError("The batch no longer exists")
        batch = on_this_computer(batch, ctx.scan_worker is None)  # a process-on-worker run always has a scan_worker unless it is on this computer
        count = len(parts) if parts else 1
        files = ctx.files
        disk = ctx.scan_worker.id if ctx.scan_worker is not None else LOCAL_ID
        if card.split_of is None:  # a part card keeps its "Part N of T" label and its link, whatever this run splits into
            self._passes.update(card.id, part_number=1 if parts else None, part_count=count if parts else None)
        for number, child in sorted(existing.items()):
            if parts and 2 <= number <= count:
                continue  # still a part: refreshed below
            child_root, output_dir, _ = self._card_folders(batch, child.id, child.number, child.work_folder)
            if child.status == "running":
                ctx.log(f"Part {number} of this card is running, so it is left with its earlier split")
                continue
            self._passes.delete(child.id)
            self._discard(child_root, output_dir, files, disk, card.batch_id)
        if not parts:
            return
        now = self._now()
        overrides = _part_overrides(self._passes.get(card.id).overrides)
        steps_used = [step.model_dump() for step in steps]
        for number in range(2, count + 1):
            data = PiecesData(items=parts[number - 1])
            rows = copy.deepcopy(stages)
            rows[-1].update(output=data.model_dump(mode="json"), video=None)  # the limit stage's output is this part
            fields = dict(stage_index=index + 1, stage_key="", stages=rows, resume_at=index + 1, steps_used=steps_used, overrides=overrides,
                          pipeline_id=card.pipeline_id, split_of=card.id, worker_id=card.worker_id, work_folder=card.work_folder, part_number=number, part_count=count,
                          output=None, error=None, blocked_reason=None, blocked_choices=[], blocked_items=[], started_at=None, finished_at=None,
                          waiting_worker=None, status="queued" if batch.auto_run else "held")
            child = existing.get(number)
            if child is None:
                child = self._passes.create(batch.id, now, overrides, run_id=card.run_id, folder=card.folder, status=fields["status"])
                child = self._passes.update(child.id, **fields)
            else:
                kept = None if child.status == "running" else self._passes.update(child.id, only_if_status=child.status, **fields)
                if kept is None:
                    ctx.log(f"Part {number} of this card is running, so it is left with its earlier split")
                    continue
                child = kept
            child_root, output_dir, work_dir = self._card_folders(batch, child.id, child.number, child.work_folder)
            self._prepare(child_root, output_dir, work_dir, owner=f"{batch.id}:{child.id}", files=files)  # its own result folder, which its run will keep
        ctx.log(f"Made {count - 1} part card{'s' if count > 2 else ''} for the other parts of the split")

    def _execute(self, current: Pass, steps: list[StageStep], ctx: StageContext, resume: int = 0, copier: Callable[[VideoData], VideoData] | None = None) -> VideoData:
        errors = validate_pipeline(self._registry, steps)
        if errors:
            raise StageError(". ".join(errors))
        plan = []  # check every stage's settings first, so a typo does not surface after a long scan
        for step in (s for s in steps if s.enabled):
            stage = self._registry.get(step.key)
            plan.append((step, stage, build_settings(stage, {**step.settings, **current.overrides.get(step.key, {})})))
        restore_id = current.overrides.get(ROLLBACK, {}).get("cut_id")  # read before the one-run flags are cleared
        restore = isinstance(restore_id, int)
        cut = _cut_index(plan)
        if restore and (not resume or cut is None or resume > cut):
            raise StageError("A rollback runs from Apply my trims or a stage before the cut")
        restored = None
        if any(name in setting for setting in current.overrides.values() for name in _ONE_RUN):  # a send again or a chosen version is for this run only
            kept = {stage: {name: value for name, value in setting.items() if name not in _ONE_RUN} for stage, setting in current.overrides.items()}
            self._passes.update(current.id, overrides={stage: setting for stage, setting in kept.items() if setting})
        data = None
        stages: list[dict] = []  # saved after every change, so the review screen shows where the pass is
        if resume:
            kept = current.stages[:resume]
            if len(kept) < resume or [row.key for row in kept] != [step.key for step, _, _ in plan[:resume]]:
                raise StageError("The pipeline changed since the earlier stages ran. Run the whole card again")
            problem = output_problem(kept[-1], ctx.files)
            if problem:
                raise StageError(problem)
            data = kept[-1].output if kept[-1].output is not None else kept[-1].video
            stages = [row.model_dump(mode="json") for row in kept]
            if restore:  # copied out before the current cut moves aside, which replaces the previous version
                kept = archived_cut(ctx.output_dir, restore_id, ctx.files)
                if kept is None:
                    raise StageError("That cut is no longer kept, so it cannot be restored")
                restored = os.path.join(ctx.work_dir, "restored-cut" + os.path.splitext(kept["path"])[1])
                ctx.files.copy(kept["path"], restored)
            self._keep_previous_cut(current, plan, resume, ctx.output_dir, ctx.files)
            if restore:  # the restored cut is the card's cut again, so it leaves the list of earlier cuts
                _drop_cut(ctx.output_dir, restore_id, ctx.files)
            self._drop_stage_files(ctx.output_dir, resume, ctx.files)
            if resume < len(plan):  # a card that lost its worker during the final copy has no stage left to run
                ctx.log(f"Running again from {plan[resume][1].title}")
        for index, (step, stage, settings) in enumerate(plan):  # the index counts enabled stages only
            if index < resume:
                continue
            if self._passes.get(current.id) is None or self._passes.get(current.id).status != "running":
                raise _Cancelled()  # paused, stopped or deleted: no more stages
            settings = _card_settings(stage, settings, current.part_number)  # a part card's own section of the stage's settings
            if (not resume or index > resume) and isinstance(data, VideoData) and getattr(stage, "holds_for_approval", lambda _: False)(settings):  # a run from a stage holds at a later stage, not at the one it starts from
                raise _Held(data, stage.title)
            if getattr(stage, "export", False) and isinstance(data, VideoData):
                data = self._with_nas_copy(data, stages, current.id, copier)  # an export stage reads the NAS copy, which the worker's path cannot give it
            stages.append({"key": step.key, "title": stage.title, "status": "running", "started_at": self._now(), "finished_at": None})
            self._passes.update(current.id, stage_index=index, stage_key=step.key, stages=stages)
            ctx.log(f"{stage.title} started")
            before = data
            ctx.stage_report.clear()
            try:
                if restore and index == cut:  # the rollback uses the previous cut in place of the cut stage's output
                    ctx.log("Restoring the previous cut")
                    data = VideoData(path=restored, duration=ctx.ffmpeg.duration(restored), size_bytes=ctx.files.size(restored))  # the restored file's own length, as other stages record it
                else:
                    data = stage.run(data, settings, ctx)
            except BlockedError:
                stages[-1].update(status="blocked", finished_at=self._now())
                self._passes.update(current.id, stages=stages)
                raise
            except (WorkerUnreachable, Stopped):
                stages.pop()  # the stage starts again in full when the worker is back, or the card is run again
                if self._passes.get(current.id) is not None:  # not when the card was deleted while it ran
                    self._passes.update(current.id, stages=stages)
                raise
            except Exception:
                stages[-1].update(status="failed", finished_at=self._now())
                self._passes.update(current.id, stages=stages)
                raise
            finally:
                self._write_ai_calls(current.id, ctx)  # a call made before a stage failed is logged too
            details = self._details(step.key, before, data, settings, ctx)
            parts = None
            if step.key == "limit_length" and isinstance(data, PiecesData) and data.parts:
                parts = data.parts if len(data.parts) > 1 else None  # more than one part: parts 2 onward become cards of their own
                data = PiecesData(items=data.items)  # this card is part 1, so the stages after it see only part 1
            if isinstance(data, VideoData):
                data = self._keep_video(data, ctx.work_dir, ctx.output_dir, index, ctx.files)
            if index == cut and isinstance(data, VideoData):
                self._write_recipe(ctx.output_dir, {**cut_of(ctx.overrides), "madeAt": self._now()}, restore_id if restore else None, ctx.files)  # the cut's id, trims and source, for a later rollback
            stages[-1].update(status="done", finished_at=self._now(), details=details, output=data.model_dump(mode="json") if data is not None else None,
                              video=data.model_dump(mode="json") if isinstance(data, VideoData) else None,
                              **saved_fingerprint(step.key, settings.model_dump(mode="json", by_alias=True), recorded_choices(details)))
            self._passes.update(current.id, stages=stages)
            if step.key == "limit_length":
                self._sync_part_cards(current, steps, ctx, stages, index, parts)  # a split makes the part cards; a run that does not split removes them
            if step.key == "postiz_export":
                self._clear_postiz_choice(current.id)  # the post or skip choice was for this run only
            ctx.log(f"{stage.title} done")
        if not isinstance(data, VideoData):
            raise StageError("The pipeline did not make a video")
        return self._with_nas_copy(data, stages, current.id, copier)
