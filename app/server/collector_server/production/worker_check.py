from __future__ import annotations

import posixpath
import secrets
import threading
from collections.abc import Callable

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.errors import StateError
from collector_server.shared.worker import CHECK_OK, KEY_REFUSED, PROGRAM_NOT_FOUND, WORK_FOLDER_UNUSABLE, Worker, WorkerUnreachable
from collector_server.shared.worker_files import RemoteFiles

from .worker_store import LOCAL_NAME, WorkerRecord, WorkerStore


class WorkerCheck(CamelModel):
    """What a check found. result is ok, unreachable, key_refused, host_key_changed, program_not_found or work_folder_unusable."""

    result: str
    message: str
    address: str | None = None  # the address that answered, when one did
    checked_at: str


class WorkerChecker:
    """Test connection and Check now: logs in, runs FFmpeg and FFprobe, tries the work folder, and records the result on the worker.

    The worker it is given records a host key it has not seen before (trust on first use), so the first check is
    the one that trusts the worker. One check runs at a time.
    """

    def __init__(self, store: WorkerStore, build: Callable[[WorkerRecord], object], has_key: Callable[[str], bool], room_needed: Callable[[str], int] = lambda worker_id: 1) -> None:
        """room_needed is the free space, in bytes, that the worker's work folder must have to be of use."""
        self._store, self._build, self._has_key, self._room_needed = store, build, has_key, room_needed
        self._lock = threading.Lock()

    def check(self, worker_id: str) -> WorkerCheck:
        record = self._store.get(worker_id)
        if record.kind != "ssh":
            raise StateError(f"{LOCAL_NAME} does not need a check")
        with self._lock:
            if not self._has_key(record.id):  # without a key, ssh would try the login defaults, so nothing is tried
                return self._finish(record.id, KEY_REFUSED, "No SSH key is set. Add one for this worker, or the shared one under SSH key.")
            worker = self._build(record)
            try:
                for name, path in (("ffmpeg", record.ffmpeg_path), ("ffprobe", record.ffprobe_path)):
                    lines: list[str] = []
                    if worker.run([name, "-version"], lines.append) != 0:
                        return self._finish(record.id, PROGRAM_NOT_FOUND, f"{name} did not run at {path}: {(lines or ['no output'])[-1]}")
                problem = self._work_folder_problem(worker, record)
                if problem:
                    return self._finish(record.id, WORK_FOLDER_UNUSABLE, problem)
            except WorkerUnreachable as error:
                return self._finish(record.id, error.reason, str(error))
            address = self._store.get(record.id).last_address
            return self._finish(record.id, CHECK_OK, f"Logged in at {address}; FFmpeg and FFprobe run; the work folder can be used", address)

    def _work_folder_problem(self, worker: Worker, record: WorkerRecord) -> str | None:
        """Why process-on-worker cards could not use the work folder, or None. It is made if it is missing, and a file is written and removed in it."""
        folder = record.work_folder
        if not posixpath.isabs(folder):
            return f"The work folder must be a full path starting with /, not {folder}"
        files = RemoteFiles(worker)
        probe = posixpath.join(folder, f".short-editor-check-{secrets.token_hex(4)}")
        try:
            files.makedirs(folder)
            files.write_text(probe, "")
            files.remove(probe)
            free = files.free(folder)
        except OSError as error:
            return f"The work folder {folder} cannot be used: {error.strerror or error}"
        needed = self._room_needed(record.id)
        if free < needed:
            return f"The work folder {folder} does not have enough room: {free} bytes free, {needed} needed"
        return None

    def _finish(self, worker_id: str, result: str, message: str, address: str | None = None) -> WorkerCheck:
        self._store.record_result(worker_id, result, address=address)
        saved = self._store.get(worker_id)
        return WorkerCheck(result=result, message=message, address=address if result == CHECK_OK else None, checked_at=saved.last_checked_at or "")
