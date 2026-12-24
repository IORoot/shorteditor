from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from collector_server.shared.camel_model import CamelModel

from .pieces import PiecesData, VideoData
from collector_server.shared.pipeline import StageStep

DEFAULT_FOLDER_TEMPLATE = "{{date}}-{{name}}-{{id}}"  # the batch's folder under its output folder, unless its template says otherwise

PassStatus = Literal["queued", "held", "paused", "running", "review", "blocked", "failed", "stopped", "approved"]
ActionName = Literal["pause", "resume", "stop", "rerun", "delete", "clear_output"]
LogKind = Literal["pipeline", "ffmpeg", "ai_detect"]
# How a batch runs. "normal": the batch's folders and rendering are on its worker, or this computer. "process_on_worker": the folders stay on the NAS
# and the worker from Settings renders them. Batches made before the mode existed are "normal".
BatchMode = Literal["normal", "process_on_worker"]
NORMAL_MODE: BatchMode = "normal"  # the one place the mode values are written out
PROCESS_ON_WORKER_MODE: BatchMode = "process_on_worker"


class Batch(CamelModel):
    id: int
    name: str
    input_folder: str
    pipeline_id: int | None = None  # None only for batches made before pipelines; they keep their own steps
    steps: list[StageStep] = []
    run_on: str = "any"
    mode: BatchMode = NORMAL_MODE  # process_on_worker: folders on the NAS, rendering on the run_on worker
    output_root: str
    folder_template: str = DEFAULT_FOLDER_TEMPLATE  # the batch's folder under the output folder, with {{name}}, {{id}} and {{date}} tags
    created_at: str
    folder_pattern: str | None = None  # set for a batch made from many folders: the folders its pattern matches are its cards
    auto_run: bool = True  # on: new cards start by themselves. Off: they wait as held until started
    ignore_subfolders: bool = False  # on: the batch's one card is the input folder itself, not its subfolders
    watching: bool = False  # on: the batch keeps checking its input folder, and a new matching folder becomes a new card
    watch_interval_minutes: int = 5
    watch_settle_minutes: int = 10  # a new folder must have been quiet this long before it becomes a card
    watch_max_per_check: int = 20
    watch_last_checked_at: str | None = None
    watch_last_error: str | None = None
    watch_waiting: list[str] = []  # new folders still changing, by path


class Run(CamelModel):
    id: int
    batch_id: int
    number: int
    created_at: str


class StageRun(CamelModel):
    key: str
    title: str
    status: Literal["running", "done", "failed", "blocked"]
    started_at: str
    finished_at: str | None = None
    details: dict | None = None  # what the stage produced: the clips it found or made, or the video it wrote
    video: VideoData | None = None  # the video this stage left, kept so a later stage can run again without the earlier ones
    output: PiecesData | VideoData | None = None  # what this stage left, whatever it is: clip pieces, a video, or nothing
    fingerprint: str | None = None  # what the stage ran with (merged settings and cut-point choices), for telling when it has changed
    fingerprint_names: list[str] | None = None  # the settings in the fingerprint; None on a row saved before these were kept


class CopyTime(CamelModel):
    """When a copy to or from a worker ran. finished_at stays None while it runs, or if it was cut short."""

    started_at: str
    finished_at: str | None = None


class Pass(CamelModel):
    """A card: one folder of work in one run of a batch."""

    id: int
    batch_id: int
    run_id: int | None = None
    folder: str = ""  # the card's folder, absolute
    number: int
    status: PassStatus = "queued"
    stage_index: int = 0
    stage_key: str = ""
    blocked_reason: str | None = None
    blocked_choices: list[str] = []
    blocked_items: list[str] = []  # the clips a review pass lets you pick from
    overrides: dict[str, dict] = {}
    steps_used: list[StageStep] = []  # the steps this pass ran with, saved when it started
    stages: list[StageRun] = []  # each stage this pass has reached, with its start and end
    copy_times: dict[Literal["to", "back"], CopyTime] = {}  # a process-on-worker card's copy to its worker and of the video back
    pipeline_id: int | None = None  # the card's own pipeline, set when it is run again on one; None uses the batch's
    resume_at: int | None = None  # set while a run waits to start at this stage (counting enabled stages), reusing the video the stages before it made
    worker_id: str = ""  # the worker the card last started on: a Fallback order card's parts and resumed runs go back to it
    work_folder: str = ""  # the work folder a process-on-worker card started in on its worker; a split's parts keep their first card's
    waiting_worker: str | None = None  # the SSH worker a queued card is waiting for, while that worker cannot be reached
    waiting_reason: str | None = None  # why a queued card is not starting yet, while it waits for its worker (e.g. not enough space on worker)
    split_of: int | None = None  # a part card made by a split: the card it was split from (its part 1)
    part_number: int | None = None  # of a split video: this card's part, counting from 1; None for a video that was not split
    part_count: int | None = None  # of a split video: how many parts there are
    error: str | None = None
    output: VideoData | None = None
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None


class BatchUpdate(CamelModel):
    name: str | None = None  # None leaves the name alone
    input_folder: str | None = None  # None leaves the input folder alone; a change starts the batch again on the new folder, and not while a card is waiting or running
    output_root: str | None = None  # None leaves the output folder alone; allowed only while no card has a finished video
    folder_template: str | None = None  # None leaves the folder name alone; allowed only under the same rule as the output folder
    auto_run: bool | None = None  # None leaves it alone; turning it on starts the cards that are held
    pipeline_id: int | None = None  # None leaves the pipeline alone; takes effect on the next run, and not while a card is waiting or running
    run_on: str | None = Field(None, max_length=100)  # None leaves the worker alone; the same rule as the pipeline
    watching: bool | None = None  # None leaves it alone; only a batch made from subfolders can watch
    watch_interval_minutes: int | None = None
    watch_settle_minutes: int | None = None
    watch_max_per_check: int | None = None


class BatchMove(CamelModel):
    """A move to a worker (normal batch: run_on is the worker, output_root a NAS folder) or back to a normal batch (process-on-worker
    batch: run_on is the worker, input_folder and output_root its folders on that worker)."""
    run_on: str = Field(..., max_length=100)
    input_folder: str | None = Field(None, max_length=1000)
    output_root: str | None = Field(None, max_length=1000)


class MovePlanResult(CamelModel):
    count: int  # the files a move would copy
    total_bytes: int  # their sizes on the source
    space_needed: int  # the room the destination must have free, with headroom


class BatchesDelete(CamelModel):
    batch_ids: Annotated[list[int], Field(min_length=1, max_length=500)]


class BatchesDeleted(CamelModel):
    deleted: int


class WatchCheckResult(CamelModel):
    """What one check of a watching batch's folder did: the cards it added, the folders still settling, and any problem."""
    created: int
    waiting: list[str]
    error: str | None = None


class CutEntry(CamelModel):
    """One cut a card keeps: the one it uses now, or an earlier one a rollback can restore."""
    id: int | None = None  # None for the current cut when it was made before ids were kept
    current: bool  # the cut the card uses now
    restorable: bool  # made with its trims saved, so it can be rolled back to
    trimmed_clips: int = 0  # clips with their own trims in this cut
    source: str | None = None  # the card's source video; '' is every video
    made_at: str | None = None


class RerunFrom(CamelModel):
    stage_index: Annotated[int, Field(ge=0, le=1000)]
    confirm: bool = False  # needed when the run would replace the video on queued Postiz posts
    cut_id: Annotated[int, Field(ge=1)] | None = None  # roll back: repost this earlier cut instead of the cut this run would make
    source: Annotated[str, Field(max_length=260)] | None = None  # repost with this video as the card's source; '' is every video


class Approval(CamelModel):
    confirm: bool = False  # needed when approving would replace the video on queued Postiz posts


class CutVersionChoice(CamelModel):
    clip: Annotated[str, Field(min_length=1, max_length=100)]  # the clip piece's key, as the card's details give it
    version: Annotated[int, Field(ge=1, le=10**6)]
    confirm: bool = False  # needed for a card that is already in Review or Approved


class CutResend(CamelModel):
    clip: Annotated[str, Field(min_length=1, max_length=100)] | None = None  # None sends every clip in the card again
    confirm: bool = False


class ActionRequest(CamelModel):
    action: ActionName
    ids: Annotated[list[int], Field(min_length=1, max_length=500)]


class ActionResult(CamelModel):
    id: int
    ok: bool
    message: str = ""


class ActionResults(CamelModel):
    results: list[ActionResult]


class BatchCreate(CamelModel):
    name: str
    input_folder: str
    pipeline_id: int
    run_on: str = "any"
    mode: BatchMode = NORMAL_MODE
    output_root: str | None = None
    folder_template: str | None = None  # None uses the default folder name
    auto_run: bool = False  # off: the cards wait until the batch is started


class RunAgain(CamelModel):
    pipeline_id: int | None = None  # switch the batch to another pipeline first


class RunCard(CamelModel):
    pipeline_id: int | None = None  # run this card on another pipeline; the batch keeps its own


class Resolve(CamelModel):
    choice: str
    picks: list[int] | None = None  # the clips kept, for a Review by hand stop
    caption: str | None = Field(None, max_length=2000)  # the caption for one card, for a Post-iz stop


class BatchListItem(CamelModel):
    id: int
    name: str
    input_folder: str
    pipeline_name: str | None
    run_number: int | None
    run_at: str | None
    folder_count: int
    approved_count: int
    failed_count: int
    status: str  # empty, queued, running, review, failed or approved, derived from the cards of the newest run
    watching: bool = False
    watch_line: str | None = None  # how the watch is doing, for a watching batch


class BatchCard(CamelModel):
    batch_id: int
    pass_id: int
    folder: str = ""
    pipeline_id: int | None
    run_on: str
    started_at: str | None
    name: str
    input_folder: str
    pipeline_name: str | None
    pipeline: list[str]
    pipeline_keys: list[str] = []  # the stage key of each title in pipeline, in the same order
    status: PassStatus
    stage_title: str
    stage_position: int
    stage_count: int
    pass_number: int
    queue_position: int | None
    blocked_reason: str | None
    blocked_choices: list[str]
    blocked_items: list[str] = []
    waiting_worker: str | None = None  # the SSH worker a queued card waits for, while that worker cannot be reached
    waiting_reason: str | None = None  # why a queued card is not starting yet, while it waits for its worker (e.g. not enough space on worker)
    error: str | None
    output: VideoData | None
    can_resume_from: list[bool] = []  # per stage of `pipeline`: whether a run can start there, using the output kept from the stage before
    start_reasons: list[str | None] = []  # per stage: why a run can't start there, or None
    changed: list[bool] = []  # per stage: its settings or cut-point choice changed since its last run
    last_export: ExportRecord | None = None  # the card's newest Postiz record, for the board's Posted badge
    has_previous_cut: bool = False  # the card keeps a previous cut to roll back to
    split_of: int | None = None  # a part card: the pass id of the card it was split from
    split_of_pass_number: int | None = None  # a part card: the pass number of the card it was split from, shown as "from pass N"
    part_number: int | None = None  # of a split video: this card's part, from 1
    part_count: int | None = None  # of a split video: the number of parts


class BatchDetail(CamelModel):
    batch: Batch
    passes: list[Pass]


class LogEntry(CamelModel):
    at: str
    text: str


class LogLines(CamelModel):
    lines: list[str]
    entries: list[LogEntry] = []  # the same lines with the time each was written


class WorkerInfo(CamelModel):
    id: str
    label: str


class PipelineChoice(CamelModel):
    id: int
    name: str
    stage_count: int


class Defaults(CamelModel):
    output_root: str
    workers: list[WorkerInfo]


PreviewStatus = Literal["will_create", "already_batched", "no_videos", "unreadable"]


class FolderPreviewRequest(CamelModel):
    parent_folder: str
    pattern: str
    output_root: str | None = None  # when given, a folder that would overlap the parent is refused up front
    run_on: str = "any"  # a worker's id reads the folders on that worker; any other choice reads this computer's disk


class PreviewItem(CamelModel):
    name: str
    path: str
    clip_count: int
    status: PreviewStatus


class FolderPreview(CamelModel):
    matches: list[PreviewItem]
    not_matching: int
    truncated: bool = False


class BulkCreate(CamelModel):
    parent_folder: str
    pattern: str
    name: str | None = None  # the batch's name; None uses the parent folder's name
    name_template: str = "{name}"
    ignore_subfolders: bool = False  # on: the parent folder is the one card, and the pattern is not used
    pipeline_id: int
    run_on: str = "any"
    mode: BatchMode = NORMAL_MODE  # process_on_worker: the folders stay on the NAS and the run_on worker renders them
    output_root: str | None = None
    folder_template: str | None = None  # None uses the default folder name
    auto_run: bool = False  # off: the cards wait until the batch is started
    watching: bool = False  # keep checking the parent folder: a new matching folder becomes a new card of this batch
    watch_existing: bool = True  # when watching: the folders already there become cards (else they are skipped for good)
    watch_interval_minutes: int = 5
    watch_settle_minutes: int = 10
    watch_max_per_check: int = 20


class BulkResult(CamelModel):
    created: list[Batch]
    skipped: list[PreviewItem]


class ExportPost(CamelModel):
    id: str  # the Postiz post ID
    integration: str = ""  # the Postiz channel ID the post belongs to


class ExportPostState(CamelModel):
    id: str  # the Postiz post ID
    replaced: bool  # whether a replace has put the new video on this post


class ExportRecord(CamelModel):
    """One try at sending a card's finished video to Postiz, for the Output tab and for refusing a second post."""

    id: int
    card_id: int | None = None  # None once the card has gone (Run again, delete): the record stays
    batch_id: int = 0
    source_folder: str = ""
    sha256: str
    status: Literal["uploading", "uploaded", "queued", "unclear", "checked", "failed"]
    media_id: str | None = None
    queue_id: str | None = None
    pipeline_id: str | None = None
    folder: str | None = None
    post_type: str | None = None
    caption: str = ""
    message: str = ""
    created_at: str
    updated_at: str
    batch_name: str = ""
    card_number: int = 0
    kind: Literal["post", "replace", "upload"] = "post"
    post_ids: list[ExportPost] = []  # one per channel, when the video was queued
    replaces_id: int | None = None  # the record a replace replaced
    replaced_media_id: str | None = None  # that record's media ID, for the Output tab
    post_states: list[ExportPostState] = []  # for a replace: whether each post now has the new video
    group_id: str | None = None  # the Postiz group of the queued posts, for the group lookup; None on records from before it was saved
    trims: dict | None = None  # the cut of the video the queued posts show: the run's trims by clip; None on records from before they were saved
    source: str | None = None  # the source video the queued posts were cut from, '' for every video; None on records from before it was saved


class TrimBody(CamelModel):
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(gt=0, allow_inf_nan=False)


class StageSettingsSave(CamelModel):
    changes: dict[str, Any] = Field(default={}, max_length=50)  # the changed settings, by the schema's names


class TimelineOpened(CamelModel):
    """The clips of a card whose proxy and frame strip are ready."""

    clips: list[str]


class TrimsSave(CamelModel):
    clip: str = Field(min_length=1, max_length=260)
    trims: list[TrimBody] = Field(max_length=200)


class VideoFolder(CamelModel):
    """A folder the user picked a video from, so the AI test preview may serve its videos."""
    folder: str = Field(min_length=1, max_length=4096)
