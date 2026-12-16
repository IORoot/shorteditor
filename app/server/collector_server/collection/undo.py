from __future__ import annotations

from collections.abc import Callable

from .collector_repository import CollectorRepository
from .domain import RunRecord
from .file_transfer import FileTransfer, TransferError
from .move_repository import MoveRepository
from .run_repository import RunRepository
from .source_choice import by_source
from .worker_transfer import WorkerTransfer


class UndoService:
    def __init__(
        self,
        moves: MoveRepository,
        runs: RunRepository,
        files: FileTransfer,
        collectors: CollectorRepository | None = None,
        worker_files: Callable[[str], WorkerTransfer] | None = None,
    ) -> None:
        """A run on a worker is undone on that worker: worker_files gives its file operations by the worker's id in Settings."""
        self._moves = moves
        self._runs = runs
        self._files = files
        self._collectors = collectors
        self._worker_files = worker_files

    def _files_for(self, run: RunRecord) -> FileTransfer | WorkerTransfer:
        if run.worker_id and self._worker_files:  # a Fallback order run is undone where it ran, whatever the order says now
            return self._files if run.worker_id == "local" else self._worker_files(run.worker_id)
        collector = self._collectors.get(run.collector_id) if self._collectors else None
        return by_source(collector, self._files, self._worker_files) if collector else self._files

    def undo(self, run_id: int) -> RunRecord:
        run = self._runs.get(run_id)
        if run is None:
            raise LookupError("Run not found")
        if not run.can_undo:
            raise ValueError("This run can't be undone")
        files = self._files_for(run)
        restored, skipped = 0, 0
        # Rows are replayed newest first, so files go before the folders the run created.
        for record in reversed(self._moves.for_run(run_id)):
            try:
                if record.transfer == "mkdir":
                    self._try_remove_folder(files, record.destination)  # a folder that still holds files is left alone
                elif self._reverse(files, record.transfer, record.source, record.destination):
                    restored += 1
                else:
                    skipped += 1
            except (OSError, TransferError):
                skipped += 1
        note = f"Undone: restored {restored}" + (f", {skipped} could not be restored" if skipped else "")
        updated = self._runs.update(run_id, outcome=f"{run.outcome} · {note}", can_undo=False)
        assert updated is not None
        return updated

    @staticmethod
    def _try_remove_folder(files: FileTransfer | WorkerTransfer, folder: str) -> None:
        try:
            files.remove_folder(folder)
        except (OSError, TransferError):
            pass

    @staticmethod
    def _reverse(files: FileTransfer | WorkerTransfer, transfer: str, source: str, destination: str) -> bool:
        if transfer == "move":
            if files.exists(source) or not files.exists(destination):
                return False
            files.move(destination, source)
            return True
        if not files.exists(destination):
            return False
        files.remove(destination)
        return True
