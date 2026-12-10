from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.clock import Clock
from collector_server.shared.database import Database

from .options_repository import ENGINE_AI, VIDEO_FRAME_MODE_SPREAD, VIDEO_INPUT_PROXY, TaggingOptions, TaggingOptionsRepository
from .run_store import (
    ITEM_DONE, ITEM_FAILED, MODE_ALL, MODE_PENDING, MODE_RETAG, RUN_PAUSED, RUN_RUNNING, Claimed, NothingToTag, RunAlreadyGoing, RunMode, RunRow, RunStatus, RunStore,
)
from .stamps import CurrentStamps
from .tagger import TaggingError

LASTING_FAILURES_BEFORE_PAUSE = 5  # failures in a row that will not get better by trying the next file, after which the run pauses itself
FAILURES_LISTED = 20
UNEXPECTED_FAILURE = "Something went wrong tagging this file. Try it on its own to see the error"
RESTART_PAUSE_MESSAGE = "The app was restarted, so the run was paused. Resume it when you are ready"
NOTHING_TO_TAG: dict[RunMode, str] = {
    MODE_PENDING: "Nothing to tag: there are no pending files. Scan a folder first",
    MODE_RETAG: "Nothing to re-tag: no files are out of date",
    MODE_ALL: "Nothing to tag: no files are pending or out of date",
}
POLL_SECONDS = 0.5  # how often the dispatcher looks again with nothing to wake it, which is how a changed concurrency is noticed
SHUTDOWN_SECONDS = 5.0  # the longest shutdown waits for files that are being tagged

log = logging.getLogger(__name__)


class RunRefused(Exception):
    """A run could not be started or changed. The message is for the user and status is the HTTP status the API answers with."""

    def __init__(self, message: str, *, status: int) -> None:
        super().__init__(message)
        self.status = status


class RunPreview(CamelModel):
    """What starting a run would do now. It has no cost in money on purpose: prices change, so the app does not guess them."""

    files: int
    images: int
    videos: int
    folders: int
    requests: int  # model requests: one per file
    images_sent: int  # images or videos sent in all, given the current video options
    pending: int  # files not yet tagged, whatever the mode
    stale: int  # tagged files that are out of date, whatever the mode


class RunFailure(CamelModel):
    file_id: int
    file_name: str
    message: str


class RunView(CamelModel):
    id: int
    status: RunStatus
    message: str | None  # why the run paused itself, or was paused by a restart
    total: int
    done: int
    failed: int
    skipped: int
    queued: int
    running: int
    concurrency: int
    started_at: str
    finished_at: str | None
    failures: list[RunFailure]  # the latest failed files


def images_sent_per_video(options: TaggingOptions) -> int:
    """How many images, or videos, one video sends to the model."""
    if options.video_input == VIDEO_INPUT_PROXY:
        return 1
    return options.video_frame_count if options.video_frame_mode == VIDEO_FRAME_MODE_SPREAD else 1


class RunManager:
    """Runs of tagging: starts them over the pending files, tags the files of the running run on worker threads, and pauses, resumes and stops them.

    Until start_threads() is called nothing runs by itself: step() tags one file on the calling thread, which is how tests drive it.
    A file is saved by the tagger the moment its answer is back, so a crash loses only the requests that were in flight.
    Call recover() once at startup, before start_threads(), and shutdown() when the app stops."""

    def __init__(
        self, db: Database, options: TaggingOptionsRepository, tag: Callable[[int], object], clock: Clock, *,
        current_stamps: Callable[[], CurrentStamps] = lambda: {}, poll_seconds: float = POLL_SECONDS, shutdown_seconds: float = SHUTDOWN_SECONDS,
    ) -> None:
        """current_stamps gives the stamp a file of each kind would get now (Tagger.current_stamps); without it no file is out of date."""
        self._store, self._options, self._tag, self._clock = RunStore(db), options, tag, clock
        self._current_stamps = current_stamps
        self._poll, self._shutdown_wait = poll_seconds, shutdown_seconds
        self._wake = threading.Condition()
        self._workers: set[threading.Thread] = set()
        self._dispatcher: threading.Thread | None = None
        self._stopping = False
        self._lasting_in_a_row = 0

    # ---- reading ------------------------------------------------------------------------------------------------------

    def preview(self, mode: RunMode = MODE_PENDING) -> RunPreview:
        """What a run of the mode would do now, with the number of pending files and of out of date files, so the user can choose between them."""
        current, options = self._current_stamps(), self._options.get()
        counted = {each: self._store.files_to_tag(each, current) for each in (MODE_PENDING, MODE_RETAG)}
        found = counted[mode] if mode in counted else self._store.files_to_tag(mode, current)
        files = found.images + found.videos
        sends = options.engine == ENGINE_AI  # Apple Vision runs on this Mac: no request is made and nothing is sent
        return RunPreview(
            files=files, images=found.images, videos=found.videos, folders=found.folders,
            requests=files if sends else 0, images_sent=found.images + found.videos * images_sent_per_video(options) if sends else 0,
            pending=counted[MODE_PENDING].images + counted[MODE_PENDING].videos, stale=counted[MODE_RETAG].images + counted[MODE_RETAG].videos,
        )

    def current(self) -> RunView | None:
        """The run that is going or paused, else the latest one that ended, else None."""
        run = self._store.active() or self._store.latest()
        return self._view(run) if run else None

    def is_being_tagged(self, file_id: int) -> bool:
        return self._store.is_running(file_id)

    def _view(self, run: RunRow) -> RunView:
        counts = self._store.counts(run.id)
        return RunView(
            id=run.id, status=run.status, message=run.message, total=sum(counts.values()), done=counts["done"], failed=counts["failed"],
            skipped=counts["skipped"], queued=counts["queued"], running=counts["running"], concurrency=self._options.get().concurrency,
            started_at=run.created_at, finished_at=run.finished_at,
            failures=[RunFailure(file_id=f.file_id, file_name=os.path.basename(f.path) if f.path else f"File {f.file_id}", message=f.message) for f in self._store.failures(run.id, FAILURES_LISTED)],
        )

    # ---- controlling a run ----------------------------------------------------------------------------------------------

    def start(self, mode: RunMode = MODE_PENDING) -> RunView:
        """Start a run over the files of the listed folders that the mode covers: the pending ones, the tagged ones that are out of date, or both.
        The list is fixed now. Raises RunRefused when one is already going or there is nothing to tag."""
        try:
            run = self._store.create(self._now(), mode, self._current_stamps())
        except RunAlreadyGoing as error:
            raise RunRefused("A run is already going. Pause or stop it first", status=409) from error
        except NothingToTag as error:
            raise RunRefused(NOTHING_TO_TAG[mode], status=400) from error
        with self._wake:
            self._lasting_in_a_row = 0
        self._notify()
        return self._view(run)

    def pause(self) -> RunView:
        run = self._store.active()
        if run is None:
            raise RunRefused("There is no run to pause", status=409)
        if run.status == RUN_PAUSED:
            raise RunRefused("The run is already paused", status=409)
        self._store.change_status(run.id, only_from=RUN_RUNNING, to=RUN_PAUSED)
        return self._after(run.id)

    def resume(self) -> RunView:
        run = self._store.active()
        if run is None:
            raise RunRefused("There is no run to resume", status=409)
        if run.status != RUN_PAUSED:
            raise RunRefused("The run is not paused", status=409)
        self._store.change_status(run.id, only_from=RUN_PAUSED, to=RUN_RUNNING)
        with self._wake:
            self._lasting_in_a_row = 0
        self._notify()
        return self._after(run.id)

    def stop(self) -> RunView:
        run = self._store.active()
        if run is None:
            raise RunRefused("There is no run to stop", status=409)
        self._store.stop(run.id, self._now())
        return self._after(run.id)

    def _after(self, run_id: int) -> RunView:
        run = self._store.get(run_id)
        assert run is not None
        return self._view(run)

    # ---- startup and shutdown -------------------------------------------------------------------------------------------

    def recover(self) -> None:
        """Put right what a stop of the app left: files that were running are queued again. A run that was going goes on, or with auto resume
        off comes back paused; a paused run stays paused. A run with nothing left to do is finished."""
        now = self._now()
        self._store.requeue_running(now)
        run = self._store.active()
        if run is None:
            return
        if run.status == RUN_RUNNING and not self._options.get().auto_resume:
            self._store.change_status(run.id, only_from=RUN_RUNNING, to=RUN_PAUSED, message=RESTART_PAUSE_MESSAGE)
        self._store.finish_if_idle(run.id, now)

    def start_threads(self) -> None:
        """Begin tagging the running run's files in the background, at most `concurrency` at a time."""
        with self._wake:
            if self._dispatcher is not None:
                return
            self._stopping = False
            self._dispatcher = threading.Thread(target=self._dispatch, name="tagging-run-dispatcher", daemon=True)
        self._dispatcher.start()

    def start_safely(self) -> None:
        """recover() then start_threads(), for the app's startup: a failure of either is logged and does not stop the app starting."""
        for step in (self.recover, self.start_threads):
            try:
                step()
            except Exception:  # noqa: BLE001 - tagging being broken must not stop the rest of the app
                log.exception("tagging runs could not %s at startup", step.__name__.replace("_", " "))

    def shutdown(self) -> None:
        """Stop taking files and give the ones being tagged a short time to finish. Any that do not stay running in the database,
        and are queued again by recover() at the next start."""
        with self._wake:
            self._stopping = True
            self._wake.notify_all()
            dispatcher, workers = self._dispatcher, list(self._workers)
        deadline = time.monotonic() + self._shutdown_wait
        for thread in ([dispatcher] if dispatcher else []) + workers:
            thread.join(max(0.0, deadline - time.monotonic()))

    def is_stopped(self) -> bool:
        """Whether shutdown was asked for and no thread of the manager is left."""
        with self._wake:
            return self._stopping and not self._workers and (self._dispatcher is None or not self._dispatcher.is_alive())

    # ---- tagging --------------------------------------------------------------------------------------------------------

    def step(self) -> bool:
        """Tag the next queued file of the running run on this thread. False when nothing was taken (paused, or nothing queued)."""
        claimed = self._store.claim_next()
        if claimed is None:
            return False
        self._tag_one(claimed)
        return True

    def _dispatch(self) -> None:
        while True:
            with self._wake:
                if self._stopping:
                    return
            try:
                self._launch_available()
            except Exception:  # noqa: BLE001 - the dispatcher must not die: the next pass tries again
                log.exception("tagging run dispatcher failed")
            with self._wake:
                if self._stopping:
                    return
                self._wake.wait(self._poll)

    def _launch_available(self) -> None:
        while True:
            limit = self._options.get().concurrency
            with self._wake:
                if self._stopping or len(self._workers) >= limit:
                    return
                # Claiming checks the run is running in the same transaction, so a file claimed just before pause() is legitimately in
                # flight: like the others already being tagged, it finishes and is saved. Only files not yet claimed are held back.
                claimed = self._store.claim_next()
                if claimed is None:
                    return
                worker = threading.Thread(target=self._work, args=(claimed,), name=f"tagging-file-{claimed.file_id}", daemon=True)
                self._workers.add(worker)
            worker.start()

    def _work(self, claimed: Claimed) -> None:
        try:
            self._tag_one(claimed)
        finally:
            with self._wake:
                self._workers.discard(threading.current_thread())
                self._wake.notify_all()

    def _tag_one(self, claimed: Claimed) -> None:
        lasting = False
        try:
            self._tag(claimed.file_id)
            state, message = ITEM_DONE, None
        except TaggingError as error:
            state, message, lasting = ITEM_FAILED, str(error), error.lasting
        except Exception:  # noqa: BLE001 - one file going wrong must not end the run
            log.exception("tagging file %s failed", claimed.file_id)
            state, message = ITEM_FAILED, UNEXPECTED_FAILURE
        now = self._now()
        self._store.record(claimed, state, message, now)
        if self._count_lasting(lasting) >= LASTING_FAILURES_BEFORE_PAUSE:
            self._store.change_status(claimed.run_id, only_from=RUN_RUNNING, to=RUN_PAUSED, message=_safety_stop_message(message or ""))
        self._store.finish_if_idle(claimed.run_id, now)

    def _count_lasting(self, lasting: bool) -> int:
        """The failures in a row, counting this file, that will not get better by trying the next file. Any other outcome starts the count again."""
        with self._wake:
            self._lasting_in_a_row = self._lasting_in_a_row + 1 if lasting else 0
            return self._lasting_in_a_row

    def _notify(self) -> None:
        with self._wake:
            self._wake.notify_all()

    def _now(self) -> str:
        return self._clock.now().isoformat()


def _safety_stop_message(reason: str) -> str:
    return f"The run was paused after {LASTING_FAILURES_BEFORE_PAUSE} files in a row failed for a reason that trying more files will not fix: {reason.rstrip('.')}. Fix it, then resume"
