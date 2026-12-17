from __future__ import annotations

from typing import Literal

from pydantic import Field

from ..shared.camel_model import CamelModel


class ActiveRequest(CamelModel):
    active: bool


class CollectorCreate(CamelModel):
    name: str


class ScheduleDraft(CamelModel):
    enabled: bool
    kind: Literal["daily", "weekly", "monthly", "cron"]
    time: str = Field(pattern=r"^\d{2}:\d{2}$")
    weekdays: list[int] = Field(default_factory=list)
    day_of_month: int = Field(default=1, ge=1, le=31)
    cron: str = ""
    # Auto-collect: instead of a schedule, look at the source and run when matching files have stopped changing.
    mode: Literal["schedule", "auto"] = "schedule"
    poll_seconds: int = Field(default=60, ge=30, le=86400)
    settle_seconds: int = Field(default=120, ge=30, le=86400)
    max_files: int = Field(default=50, ge=1, le=100000)


class Schedule(ScheduleDraft):
    summary: str
    next_run: str | None
    last_checked: str | None = None  # ISO time of the last look at the source, while auto-collecting


class StatusNote(CamelModel):
    tone: Literal["warn", "bad"]
    text: str


SourceType = Literal["local", "worker"]
GroupBy = Literal["none", "day", "week", "month"]
Transfer = Literal["move", "copy", "link"]


RuleKind = Literal["name", "glob", "regex", "date_range", "weekday", "window", "random"]
DateSourceKind = Literal["modified", "created", "filename"]


class RandomSelection(CamelModel):
    enabled: bool = False
    mode: Literal["count", "percent"] = "percent"
    value: int = 10
    scope: Literal["overall", "folder"] = "overall"
    seed: int = 0  # 0 = a new random sample every run; any other number always gives the same sample


class FilterRule(CamelModel):
    kind: RuleKind
    exclude: bool = False
    value: str = ""
    date_from: str = ""
    date_to: str = ""
    days: list[int] = Field(default_factory=list)
    start: str = ""
    end: str = ""
    case_sensitive: bool = False
    date_source: DateSourceKind = "modified"
    filename_pattern: str = ""
    random: RandomSelection = Field(default_factory=lambda: RandomSelection(enabled=True))


class FilterGroup(CamelModel):
    rules: list[FilterRule] = Field(default_factory=list)


class CollectorConfig(CamelModel):
    name: str
    source_type: SourceType = "local"
    worker_id: str = ""  # a worker from Settings, for a worker source; the folders are then paths on that worker
    input_folder: str
    output_folder: str = ""
    folder_template: str = "{date:YYYY-MM-DD}_{weekday}"
    group_by: GroupBy = "day"
    transfer: Transfer = "move"
    suffix: str = ""
    filters: list[FilterGroup] = Field(default_factory=list)
    date_source: DateSourceKind = "modified"
    filename_pattern: str = ""


class Collector(CamelModel):
    id: int
    name: str
    active: bool = True
    source: str
    transfer: Transfer
    config: CollectorConfig
    schedule: Schedule
    status_note: StatusNote | None = None


class FolderPreviewRequest(CamelModel):
    folder_template: str
    output_folder: str = ""
    group_by: GroupBy = "day"
    suffix: str = ""
    sample_date: str | None = None
    window_name: str = "Morning"
    window_start: str = "09-00"


class ClipVerdict(CamelModel):
    name: str
    when: str
    label: str
    selected: bool
    reason: str


class FilterPreviewResult(CamelModel):
    clips: list[ClipVerdict]
    selected_count: int
    total: int
    truncated: bool = False


class FolderPreview(CamelModel):
    relative_path: str
    full_path: str


BrowseMode = Literal["folders", "videos"]  # folders only, or also the video files in a folder (the AI test modal's picker)


class BrowseEntry(CamelModel):
    name: str
    path: str
    is_file: bool = False  # True for a video file in the videos mode; always sent, False for a folder


class BrowseResult(CamelModel):
    path: str
    parent: str | None
    entries: list[BrowseEntry]


class Run(CamelModel):
    id: int
    collector_id: int
    started_at: str
    trigger: Literal["scheduled", "manual", "caught_up", "watched"]
    status: Literal["running", "done", "skipped", "failed"]
    outcome: str
    can_undo: bool


class PlanGroup(CamelModel):
    folder: str
    path: str
    renamed: bool
    count: int
    bytes: int
    sample: list[str]


class PlanResult(CamelModel):
    transfer: Transfer
    total_files: int
    total_bytes: int
    folder_count: int
    groups: list[PlanGroup]
    notes: list[str]
    unmatched: int = 0
    not_selected: int = 0
    left_in_place: int = 0
    held_back: int = 0  # matching files an auto-collect cap leaves for a later run
    left_sample: list[str] = Field(default_factory=list)
