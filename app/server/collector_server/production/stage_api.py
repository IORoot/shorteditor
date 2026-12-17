from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, Protocol

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.pipeline import StageStep

from collector_server.shared.worker_files import LOCAL_FILES, Files

from .pieces import Kind, StageData

if TYPE_CHECKING:
    from collector_server.shared.ffmpeg import FfmpegRunner
    from collector_server.shared.worker import Worker
    from .postiz_client import PostizClient
    from .proxy_cache import ProxyCache


POST_IT = "Post it"  # the choice that approves a post in manual mode
TRY_AGAIN = "I checked Postiz: try again"  # the choice after Postiz gave no readable answer
POST_AS_NEW = "Post as new"  # the choice when the earlier Postiz posts are gone: queue a new item
SKIP = "Skip"  # the choice when the earlier Postiz posts are gone: approve the card, send nothing


class BlockedError(Exception):
    """A stage cannot finish without the user choosing what to do. items are the clips the user may pick from."""

    def __init__(self, reason: str, choices: list[str], items: list[str] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.choices = choices
        self.items = items or []


class StageError(Exception):
    """A stage failed for a reason the user can read as it is."""


DEFAULT_AI_MODEL = "nvidia/nemotron-3.5-super-vl"  # the OpenRouter model used when Settings names none


@dataclass
class StageContext:
    input_folder: str
    work_dir: str
    output_dir: str
    ffmpeg: FfmpegRunner  # runs on the card's worker
    log: Callable[[str], None]
    local_ffmpeg: FfmpegRunner | None = None  # runs on this computer, for the probes of folder scans; None uses ffmpeg
    cache_root: str | None = None  # where saved results of slow steps (Detect action) live; None turns saving off
    cache_scope: str = ""  # the id of the worker the clips are on, so a saved result is its own; "" for this computer's clips
    ai_key: str | None = None  # the OpenRouter key from Settings, for the AI stages only
    ai_model: str = DEFAULT_AI_MODEL  # the OpenRouter model from Settings, for the AI stages only
    exports: ExportStore | None = None  # the records of tries to send a video out, for the export stages only
    postiz: Callable[[], PostizClient | None] = lambda: None  # the Postiz connection from Settings, for the export stages only
    card_id: int = 0  # the card being run
    labels: dict[str, str] = field(default_factory=dict)  # name, id and date of this run, for the tags in stage text
    stage_report: dict = field(default_factory=dict)  # what a stage wants shown in its card details, besides what it made (Detect action: the cut-point versions)
    overrides: dict = field(default_factory=dict)  # the card's settings for this run, by stage: the cut and source a queued record keeps
    files: Files = LOCAL_FILES  # the disk the batch's files are on: this computer's, or its worker's
    scan_worker: Worker | None = None  # the worker that holds the batch's clips: the scan reads its folders there. None reads this computer's disk
    source_path: str = ""  # the card's folder inside the batch's scan folder, with / between folders, for a stage's source pattern
    part_number: int | None = None  # of a split video: this card's part, from 1; None for a video that was not split
    first_card_id: int | None = None  # of a split video: the first card, which is part 1; its export record gives part 2 its time
    proxies: ProxyCache | None = None  # the kept AI proxies, for the Detect action's proxy send mode
    batch_id: int = 0  # the batch the card belongs to, which keeps its AI proxies
    proxy_worker: Worker | None = None  # where an AI proxy is encoded: the card's worker when its clips are there, else this computer
    ai_calls: list[dict] = field(default_factory=list)  # one record per chunk the Detect action sends, for the AI detect log: model, mode, source times, answers, error


class ExportStore(Protocol):
    """What an export stage may do with the records of its tries. Every record belongs to one card."""

    def for_card(self, card_id: int): ...  # noqa: ANN201 - the newest record, or None

    def by_sha(self, sha256: str): ...  # noqa: ANN201 - a finished record for this exact file, or None

    def start(self, card_id: int, sha256: str, caption: str, kind: str = "post", replaces_id: int | None = None) -> int: ...

    def update(self, record_id: int, **fields) -> None: ...  # noqa: ANN003

    def delete(self, record_id: int) -> None: ...


class Stage(Protocol):
    key: str
    title: str
    settings_model: type[CamelModel]
    transitions: dict[Kind, Kind]
    position: Literal["first", "last", "any"]

    def run(self, data: StageData, settings: CamelModel, ctx: StageContext) -> StageData: ...
