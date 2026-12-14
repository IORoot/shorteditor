from __future__ import annotations

from collections.abc import Callable

from ..shared.clock import Clock
from .collector_repository import CollectorRepository
from .domain import CollectorRecord
from .config_rules import validate_config
from .filter_preview import FilterPreviewer
from .planner import TransferPlanner
from .models import Collector, CollectorConfig, CollectorCreate, FilterPreviewResult, FolderPreview, FolderPreviewRequest, Run, Schedule, ScheduleDraft, StatusNote
from .presenters import format_moment, present_run
from .preview import FolderPreviewer
from .run_repository import RunRepository
from .schedule import ScheduleRule
from .scheduler import WatchInfo


class CollectorService:
    def __init__(self, collectors: CollectorRepository, runs: RunRepository, clock: Clock, watch_info: Callable[[int], WatchInfo | None] = lambda collector_id: None,
                 worker_exists: Callable[[str], bool] = lambda worker_id: True, worker_label: Callable[[str], str] = lambda worker_id: worker_id, planner: TransferPlanner | None = None) -> None:
        """worker_exists says whether a worker is defined in Settings; worker_label is the name shown for it."""
        self._worker_exists, self._worker_label = worker_exists, worker_label
        self._watch_info = watch_info
        self._collectors = collectors
        self._runs = runs
        self._clock = clock
        self._filter_previewer = FilterPreviewer(planner or TransferPlanner(clock), clock)

    def list_collectors(self) -> list[Collector]:
        return [self._present(record) for record in self._collectors.list()]

    def get_collector(self, collector_id: int) -> Collector | None:
        record = self._collectors.get(collector_id)
        return self._present(record) if record else None

    def set_active(self, collector_id: int, active: bool) -> Collector | None:
        record = self._collectors.set_active(collector_id, active, self._clock.now())
        return self._present(record) if record else None

    def create_collector(self, request: CollectorCreate) -> Collector:
        name = request.name.strip()
        if not name:
            raise ValueError("Give the collector a name")
        return self._present(self._collectors.add(name, ""))

    def duplicate_collector(self, collector_id: int) -> Collector | None:
        """A copy with the same folders, filters and schedule times, named "... copy". Its schedule starts off, so the two never run side by side on their own."""
        record = self._collectors.get(collector_id)
        if record is None:
            return None
        config = record.config().model_copy(update={"name": f"{record.name} copy"})
        copy = self._collectors.add_with_config(config)
        draft = record.draft().model_copy(update={"enabled": False, "mode": "schedule"})
        saved = self._collectors.save_schedule(copy.id, draft, ScheduleRule(draft).cron, self._clock.now())
        return self._present(saved) if saved else None

    def delete_collector(self, collector_id: int) -> bool | None:
        """True when deleted (kept in the trash until restored), None when the collector doesn't exist. Refuses while a run is in progress."""
        if self._collectors.get(collector_id) is None:
            return None
        if any(run.status == "running" for run in self._runs.recent(collector_id)):
            raise ValueError("A run is in progress. Wait for it to finish before deleting this collector.")
        return self._collectors.delete(collector_id, self._clock.now())

    def restore_collector(self, collector_id: int) -> Collector | None:
        """Brings a deleted collector back with its runs and moves. None when it is not in the trash. Raises ValueError when its id is taken."""
        record = self._collectors.restore(collector_id)
        return self._present(record) if record else None

    def list_runs(self, collector_id: int) -> list[Run] | None:
        if self._collectors.get(collector_id) is None:
            return None
        return [present_run(run) for run in self._runs.recent(collector_id)]

    def update_config(self, collector_id: int, config: CollectorConfig) -> Collector | None:
        validate_config(config)
        if config.source_type == "worker" and not self._worker_exists(config.worker_id):
            raise ValueError("That worker is not in Settings")
        record = self._collectors.update_config(collector_id, config)
        return self._present(record) if record else None

    def preview_folder(self, request: FolderPreviewRequest) -> FolderPreview:
        return FolderPreviewer().preview(request, self._clock.now())

    def preview_filters(self, config: CollectorConfig) -> FilterPreviewResult:
        return self._filter_previewer.preview(config)

    def save_schedule(self, collector_id: int, draft: ScheduleDraft) -> Collector | None:
        rule = ScheduleRule(draft)
        record = self._collectors.save_schedule(collector_id, draft, rule.cron, self._clock.now())
        return self._present(record) if record else None

    def _present(self, record: CollectorRecord) -> Collector:
        draft = record.draft()
        summary = "Schedule off"
        next_run = None
        if record.cron or record.enabled:
            rule = ScheduleRule(draft)
            summary = rule.summary()
            if record.enabled:
                upcoming = rule.expression().next_after(self._clock.now())
                next_run = format_moment(upcoming) if upcoming else None
        watching = self._watch_info(record.id) if record.mode == "auto" and record.active else None
        if record.mode == "auto":
            summary = f"Auto-collect: looks every {record.poll_seconds}s, runs once the folder has been still for {record.settle_seconds}s"
        schedule = Schedule(**draft.model_dump(), summary=summary, next_run=next_run, last_checked=watching.last_checked.isoformat() if watching else None)
        away = "Worker unreachable" if record.source_type == "worker" else "Source unreachable"
        note = StatusNote(tone="warn", text=f"{away}: Auto-collect is waiting for it") if watching and watching.unreachable else None
        config = record.config()
        source = f"worker://{self._worker_label(record.worker_id)}{record.source}" if record.source_type == "worker" else record.source
        return Collector(
            id=record.id,
            name=record.name,
            active=record.active,
            source=source,
            transfer=record.transfer,  # type: ignore[arg-type]
            config=config,
            schedule=schedule,
            status_note=note,
        )
