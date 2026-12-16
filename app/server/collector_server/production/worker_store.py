from __future__ import annotations

import json
import re
import secrets
from collections.abc import Callable
from typing import Literal, Protocol

from pydantic import Field

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database
from collector_server.shared.errors import InvalidInputError, NotFoundError, StateError
from collector_server.shared.worker import FALLBACK, CHECK_OK, Worker
from datetime import datetime, timezone

LOCAL_ID = "local"  # This computer: always listed, never removed
LOCAL_NAME = "This computer"
ANY = "any"  # a batch's "Run on" choice: the SSH workers in the order the user lists them
MAX_ADDRESSES = 5
DEFAULT_FFMPEG = "/opt/homebrew/bin/ffmpeg"
DEFAULT_FFPROBE = "/opt/homebrew/bin/ffprobe"
DEFAULT_WORK_FOLDER = "/tmp/short-editor-process"  # on the worker: where process-on-worker cards keep their copies
DEFAULT_CONCURRENCY = 2  # process-on-worker cards that run on one worker at once, unless its settings say otherwise
MAX_CONCURRENCY = 10

WorkerKind = Literal["local", "ssh"]

_ADDRESS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.:-]{0,252}$")  # a host name or an IP address; never an option (no leading dash)
_USER = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class WorkerSettings(CamelModel):
    """What the user sets for an SSH worker. Checked by WorkerStore before anything is saved."""

    name: str = Field(max_length=200)
    addresses: list[str] = Field(max_length=MAX_ADDRESSES)  # tried in this order
    ssh_user: str = Field(max_length=200)
    port: int = Field(default=22, ge=1, le=65535)
    ffmpeg_path: str = Field(default=DEFAULT_FFMPEG, max_length=500)
    ffprobe_path: str = Field(default=DEFAULT_FFPROBE, max_length=500)
    concurrency: int = Field(default=DEFAULT_CONCURRENCY, ge=1, le=MAX_CONCURRENCY)  # process-on-worker cards that run on it at once
    work_folder: str = Field(default="", max_length=500)  # blank saves DEFAULT_WORK_FOLDER; the worker check validates it


class WorkerRecord(WorkerSettings):
    """A worker as stored and as the API returns it. Holds no key material."""

    id: str
    kind: WorkerKind
    position: int = 0  # the order "any" tries the SSH workers in
    last_address: str | None = None  # the address that last answered
    last_checked_at: str | None = None
    last_check_result: str | None = None


def _check(settings: WorkerSettings, taken: set[str]) -> None:
    """Refuses settings that could not work, or that could be read as something else (an option, or a second command)."""
    if not settings.name.strip():
        raise InvalidInputError("A worker needs a name")
    if settings.name.strip().lower() in taken:
        raise InvalidInputError(f"There is already a worker called {settings.name.strip()}")
    if not settings.addresses:
        raise InvalidInputError("A worker needs at least one address")
    for address in settings.addresses:
        if not _ADDRESS.match(address):
            raise InvalidInputError(f"{address!r} is not a host name or IP address")
    if not _USER.match(settings.ssh_user):
        raise InvalidInputError("The SSH user name can only use letters, numbers, dots, dashes and underscores")
    for label, path in (("FFmpeg", settings.ffmpeg_path), ("FFprobe", settings.ffprobe_path)):
        if not path.startswith("/") or _CONTROL.search(path):
            raise InvalidInputError(f"The {label} path must be the full path to the program, starting with /")
    if _CONTROL.search(settings.work_folder):
        raise InvalidInputError("The work folder cannot hold line breaks or other control characters")


def _work_folder(settings: WorkerSettings) -> str:
    return settings.work_folder.strip() or DEFAULT_WORK_FOLDER


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class WorkerStore:
    """The workers in the database, in the order "any" uses them, with This computer first."""

    def __init__(self, db: Database, now: Callable[[], str] = _utc_now) -> None:
        self._db = db
        self._now = now

    def list(self) -> list[WorkerRecord]:
        rows = self._db.query("SELECT * FROM production_workers ORDER BY CASE kind WHEN 'local' THEN 0 ELSE 1 END, position, id")
        return [self._record(row) for row in rows]

    def get(self, worker_id: str) -> WorkerRecord:
        rows = self._db.query("SELECT * FROM production_workers WHERE id = ?", (worker_id,))
        if not rows:
            raise NotFoundError(f"There is no worker called {worker_id}")
        return self._record(rows[0])

    def add(self, settings: WorkerSettings) -> WorkerRecord:
        _check(settings, self._taken_names(own_id=None))
        worker_id = f"ssh-{secrets.token_hex(4)}"
        [row] = self._db.query("SELECT COALESCE(MAX(position), 0) + 1 AS next FROM production_workers WHERE kind = 'ssh'")
        self._db.execute(
            "INSERT INTO production_workers (id, name, kind, addresses, ssh_user, port, ffmpeg_path, ffprobe_path, concurrency, work_folder, position) VALUES (?, ?, 'ssh', ?, ?, ?, ?, ?, ?, ?, ?)",
            (worker_id, settings.name.strip(), json.dumps(settings.addresses), settings.ssh_user, settings.port, settings.ffmpeg_path, settings.ffprobe_path, settings.concurrency, _work_folder(settings), row["next"]),
        )
        return self.get(worker_id)

    def worker_for_ssh(self, host: str, user: str) -> str | None:
        """The id of the SSH worker for this host and user: the one already listed, or a new one named after the host.
        None when the host or user could not be a worker (an empty user, say)."""
        for record in self.list():
            if record.kind == "ssh" and record.addresses == [host] and record.ssh_user == user:
                return record.id
        taken = self._taken_names(own_id=None)
        name = next((candidate for candidate in (host, f"{host} ({user})", *(f"{host} ({user}) {n}" for n in range(2, 100))) if candidate.lower() not in taken), host)
        try:
            return self.add(WorkerSettings(name=name, addresses=[host], ssh_user=user)).id
        except InvalidInputError:
            return None

    def update(self, worker_id: str, settings: WorkerSettings) -> WorkerRecord:
        record = self.get(worker_id)
        if record.kind == "local":
            raise StateError(f"{LOCAL_NAME} is always listed and cannot be changed")
        _check(settings, self._taken_names(own_id=worker_id))
        self._db.execute(
            "UPDATE production_workers SET name = ?, addresses = ?, ssh_user = ?, port = ?, ffmpeg_path = ?, ffprobe_path = ?, concurrency = ?, work_folder = ? WHERE id = ?",
            (settings.name.strip(), json.dumps(settings.addresses), settings.ssh_user, settings.port, settings.ffmpeg_path, settings.ffprobe_path, settings.concurrency, _work_folder(settings), worker_id),
        )
        return self.get(worker_id)

    def remove(self, worker_id: str) -> None:
        if self.get(worker_id).kind == "local":
            raise StateError(f"{LOCAL_NAME} is always listed and cannot be removed")
        self._db.execute("DELETE FROM production_workers WHERE id = ?", (worker_id,))

    def fallback_order(self) -> list[str]:
        """The app-wide fallback order: the SSH workers in their listed order, then This computer, which is always last."""
        return [record.id for record in self.list() if record.kind == "ssh"] + [LOCAL_ID]

    def reorder(self, worker_ids: list[str]) -> list[WorkerRecord]:
        """Sets the order of the SSH workers, used by "any" and by the fallback order. The list must name each SSH worker exactly once.
        This computer may be listed last, as fallback_order() returns it."""
        if worker_ids[-1:] == [LOCAL_ID]:
            worker_ids = worker_ids[:-1]
        ssh_ids = [record.id for record in self.list() if record.kind == "ssh"]
        if len(set(worker_ids)) != len(worker_ids) or sorted(worker_ids) != sorted(ssh_ids):
            raise InvalidInputError("List every SSH worker once, in the order to try them")
        for position, worker_id in enumerate(worker_ids):
            self._db.execute("UPDATE production_workers SET position = ? WHERE id = ?", (position, worker_id))
        return self.list()

    def record_result(self, worker_id: str, result: str, address: str | None = None) -> None:
        """Remembers what the last check or connection found, and the address that answered (when one did), so the Workers page can show both."""
        self._db.execute(
            "UPDATE production_workers SET last_check_result = ?, last_checked_at = ?, last_address = COALESCE(?, last_address) WHERE id = ?",
            (result, self._now(), address, worker_id),
        )

    def _taken_names(self, own_id: str | None) -> set[str]:
        return {record.name.lower() for record in self.list() if record.id != own_id}

    @staticmethod
    def _record(row) -> WorkerRecord:  # noqa: ANN001 - a sqlite3.Row
        return WorkerRecord(
            id=row["id"], name=row["name"], kind=row["kind"], addresses=json.loads(row["addresses"]), ssh_user=row["ssh_user"], port=row["port"],
            ffmpeg_path=row["ffmpeg_path"], ffprobe_path=row["ffprobe_path"], concurrency=row["concurrency"], work_folder=row["work_folder"], position=row["position"],
            last_address=row["last_address"], last_checked_at=row["last_checked_at"], last_check_result=row["last_check_result"],
        )


class WorkerDirectory(Protocol):
    """The workers by id and name. Enough for checking a batch's "Run on" and for listing them."""

    def ids(self) -> list[str]: ...
    def label(self, worker_id: str) -> str: ...
    def has(self, worker_id: str) -> bool: ...


class WorkerRoster(WorkerDirectory, Protocol):
    """What the queue needs: which workers a "Run on" choice may use, in order, the worker to run on, and whether it is there."""

    def candidates(self, run_on: str) -> list[str]: ...
    def worker(self, worker_id: str) -> Worker: ...
    def available(self, worker_id: str) -> bool: ...  # False while its last check or connection failed
    def limit(self, worker_id: str) -> int: ...  # how many process-on-worker cards run on it at once
    def checked_at(self, worker_id: str) -> str | None: ...
    def check(self, worker_id: str) -> bool | None: ...  # one check now: whether it passed, or None when nothing can check it


class _CheckResult(Protocol):
    result: str


class _Checker(Protocol):
    def check(self, worker_id: str) -> _CheckResult: ...


class StoredWorkers:
    """The workers in the store, read on every call, so an edit applies at once without a restart."""

    def __init__(self, store: WorkerStore, build: Callable[[WorkerRecord], Worker], checker: _Checker | None = None) -> None:
        self._store, self._build, self._checker = store, build, checker

    def ids(self) -> list[str]:
        return [record.id for record in self._store.list()]

    def label(self, worker_id: str) -> str:
        if worker_id == FALLBACK:
            return "Fallback order"
        return next((record.name for record in self._store.list() if record.id == worker_id), worker_id)

    def has(self, worker_id: str) -> bool:
        return worker_id in self.ids()

    def candidates(self, run_on: str) -> list[str]:
        records = self._store.list()
        if run_on == FALLBACK:
            return self._store.fallback_order()
        if run_on == ANY:
            return [record.id for record in records if record.kind == "ssh"] or [LOCAL_ID]  # never the NAS by itself, unless there is no Mac
        return [run_on] if any(record.id == run_on for record in records) else []

    def worker(self, worker_id: str) -> Worker:
        return self._build(self._store.get(worker_id))

    def available(self, worker_id: str) -> bool:
        """False while the last check or connection to the worker failed. A worker never checked is tried."""
        return self._store.get(worker_id).last_check_result in (None, CHECK_OK)

    def limit(self, worker_id: str) -> int:
        return self._store.get(worker_id).concurrency

    def checked_at(self, worker_id: str) -> str | None:
        return self._store.get(worker_id).last_checked_at

    def check(self, worker_id: str) -> bool | None:
        return None if self._checker is None else self._checker.check(worker_id).result == CHECK_OK


class FixedWorkers:
    """Workers handed over as they are, for tests and for a setup with no store. Any means all of them, in the order given."""

    def __init__(self, workers: dict[str, Worker], labels: dict[str, str] | None = None) -> None:
        self._workers, self._labels = workers, labels or {}

    def ids(self) -> list[str]:
        return list(self._workers)

    def label(self, worker_id: str) -> str:
        return self._labels.get(worker_id, worker_id)

    def has(self, worker_id: str) -> bool:
        return worker_id in self._workers

    def candidates(self, run_on: str) -> list[str]:
        if run_on == FALLBACK:
            return sorted(self._workers, key=lambda worker_id: worker_id == LOCAL_ID)  # This computer last
        if run_on == ANY:
            return list(self._workers)
        return [run_on] if self.has(run_on) else []

    def worker(self, worker_id: str) -> Worker:
        return self._workers[worker_id]

    def available(self, worker_id: str) -> bool:
        return True

    def limit(self, worker_id: str) -> int:
        return DEFAULT_CONCURRENCY

    def checked_at(self, worker_id: str) -> str | None:
        return None

    def check(self, worker_id: str) -> None:
        return None


class ListedWorkers:
    """Worker ids and names only, for a service that never starts a job."""

    def __init__(self, worker_ids: list[str], labels: dict[str, str] | None = None) -> None:
        self._ids, self._labels = list(worker_ids), labels or {}

    def ids(self) -> list[str]:
        return list(self._ids)

    def label(self, worker_id: str) -> str:
        return self._labels.get(worker_id, worker_id)

    def has(self, worker_id: str) -> bool:
        return worker_id in self._ids
