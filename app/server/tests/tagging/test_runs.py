from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from collector_server.shared.clock import SystemClock
from collector_server.tagging.file_repository import FileRepository, TaggingStamp
from collector_server.tagging.folder_repository import TaggingFolderRepository
from collector_server.tagging.options_repository import TaggingOptionsRepository
from collector_server.tagging.run_manager import RunManager
from collector_server.tagging.tagger import TaggingError

from collector_server.shared.openrouter import OpenRouterError, OpenRouterRefused
from collector_server.tagging.tag_repository import TagRepository

from .support import FakeSend, make_client, register, requires_ffmpeg, write_png

RUNS = "/api/tagging/runs"
CURRENT = f"{RUNS}/current"
WAIT = 10.0  # generous: a test only waits this long when it is about to fail


def wait_until(condition, what: str = "the condition") -> None:
    deadline = time.monotonic() + WAIT
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.005)


class FakeTagger:
    """Stands in for Tagger.tag: saves the file as tagged (as the real tagger does) unless told to fail, and records how many ran at once."""

    def __init__(self, db) -> None:
        self._files = FileRepository(db)
        self.errors: dict[int, Exception] = {}
        self.error_for_all: Exception | None = None
        self.gate: threading.Event | None = None  # when set, a file waits for it before it is saved
        self.started: list[int] = []
        self.finished: list[int] = []
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def __call__(self, file_id: int) -> None:
        with self._lock:
            self.started.append(file_id)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if self.gate is not None:
                assert self.gate.wait(WAIT), "the gate was never opened"
            error = self.errors.get(file_id) or self.error_for_all
            if error:
                raise error
            self._files.replace_tags(file_id, applied=[], queued=[], stamp=TaggingStamp(engine="openrouter", model="m", vocabulary_version=1, input_settings={}, tagged_at="2026-12-10T10:00:00+00:00"))
        finally:
            with self._lock:
                self.active -= 1
                self.finished.append(file_id)


@pytest.fixture
def tagger(db) -> FakeTagger:
    return FakeTagger(db)


@pytest.fixture
def started_managers():
    """Every manager whose threads a test started, shut down afterwards so no thread outlives its test."""
    managers: list[RunManager] = []
    yield managers
    for manager in managers:
        manager.shutdown()


@pytest.fixture
def folder(tmp_path) -> Path:
    path = tmp_path / "footage"
    path.mkdir()
    return path


def files_in(db, folder: Path, count: int, kind: str = "image", prefix: str = "f") -> list[int]:
    return [register(db, folder, f"{prefix}{i}.jpg", kind=kind) for i in range(count)]


def manager_of(client) -> RunManager:
    return client.app.state.runs


def threaded(client, started_managers) -> RunManager:
    manager = manager_of(client)
    manager.start_threads()
    started_managers.append(manager)
    return manager


def current(client) -> dict:
    return client.get(CURRENT).json()


def step_all(manager: RunManager) -> int:
    steps = 0
    while manager.step():
        steps += 1
    return steps


def failing(message: str = "That image could not be read", *, lasting: bool = False, status: int = 400) -> TaggingError:
    return TaggingError(message, status=status, lasting=lasting)


# ---- starting a run ----------------------------------------------------------------------------------------------------


def test_there_is_no_current_run_before_one_starts(db, tagger):
    client = make_client(db, tag=tagger)
    assert client.get(CURRENT).json() is None


def test_a_run_takes_the_pending_files_in_listed_folders_oldest_first(db, tagger, folder, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    gone = tmp_path / "gone"
    gone.mkdir()
    first = register(db, folder, "a.jpg")
    removed = register(db, gone, "x.jpg")
    already = register(db, folder, "done.jpg")
    second = register(db, other, "b.jpg")
    FileRepository(db).replace_tags(already, applied=[], queued=[], stamp=TaggingStamp(engine="e", model="m", vocabulary_version=1, input_settings={}, tagged_at="t"))
    folders = TaggingFolderRepository(db)
    folders.remove(next(f.id for f in folders.list() if f.path == str(gone)))
    client = make_client(db, tag=tagger)

    response = client.post(RUNS)
    assert response.status_code == 201
    body = response.json()
    assert (body["status"], body["total"], body["queued"], body["done"]) == ("running", 2, 2, 0)
    step_all(manager_of(client))
    assert tagger.started == [first, second]  # oldest first; the tagged file and the file of a removed folder are left out
    assert removed not in tagger.started and already not in tagger.started


def test_nothing_to_tag_is_a_plain_400_and_starts_no_run(db, tagger, folder):
    client = make_client(db, tag=tagger)
    register(db, folder, "a.jpg")
    FileRepository(db).replace_tags(1, applied=[], queued=[], stamp=TaggingStamp(engine="e", model="m", vocabulary_version=1, input_settings={}, tagged_at="t"))
    response = client.post(RUNS)
    assert response.status_code == 400
    assert response.json()["detail"] == "Nothing to tag: there are no pending files. Scan a folder first"
    assert client.get(CURRENT).json() is None


def test_a_second_start_while_a_run_is_going_is_a_409_and_changes_nothing(db, tagger, folder):
    files_in(db, folder, 3)
    client = make_client(db, tag=tagger)
    first = client.post(RUNS).json()
    for state in ("running", "paused"):
        if state == "paused":
            client.post(f"{CURRENT}/pause")
        response = client.post(RUNS)
        assert response.status_code == 409
        assert response.json()["detail"] == "A run is already going. Pause or stop it first"
        assert current(client)["id"] == first["id"]


def test_a_new_run_can_start_after_the_last_one_finished_or_was_stopped(db, tagger, folder):
    files_in(db, folder, 2)
    client = make_client(db, tag=tagger)
    first = client.post(RUNS).json()
    step_all(manager_of(client))
    assert current(client)["status"] == "finished"
    files_in(db, folder, 2, prefix="more")
    second = client.post(RUNS).json()
    assert second["id"] != first["id"] and second["total"] == 2  # only the files still pending
    client.post(f"{CURRENT}/stop")
    assert client.post(RUNS).status_code == 201


# ---- the preview -------------------------------------------------------------------------------------------------------

PREVIEW = f"{RUNS}/preview"


def test_the_preview_counts_files_folders_requests_and_images_for_spread_frames(db, tagger, folder, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    files_in(db, folder, 3)
    files_in(db, folder, 2, kind="video", prefix="v")
    register(db, other, "z.jpg")
    client = make_client(db, tag=tagger)
    assert client.get(PREVIEW).json() == {"files": 6, "images": 4, "videos": 2, "folders": 2, "requests": 6, "imagesSent": 4 + 2 * 6, "pending": 6, "stale": 0}


def test_the_preview_counts_one_image_for_a_single_frame_video(db, tagger, folder):
    files_in(db, folder, 1)
    files_in(db, folder, 2, kind="video", prefix="v")
    client = make_client(db, tag=tagger)
    client.patch("/api/tagging/options", json={"videoFrameMode": "single"})
    assert client.get(PREVIEW).json()["imagesSent"] == 3


def test_the_preview_counts_one_proxy_per_video_in_proxy_mode(db, tagger, folder):
    files_in(db, folder, 1)
    files_in(db, folder, 2, kind="video", prefix="v")
    client = make_client(db, tag=tagger)
    client.patch("/api/tagging/options", json={"videoInput": "proxy", "videoFrameCount": 9})
    assert client.get(PREVIEW).json()["imagesSent"] == 3


def test_the_preview_with_nothing_pending_is_all_zeros(db, tagger):
    assert make_client(db, tag=tagger).get(PREVIEW).json() == {"files": 0, "images": 0, "videos": 0, "folders": 0, "requests": 0, "imagesSent": 0, "pending": 0, "stale": 0}


def test_the_preview_and_the_run_agree_on_which_files(db, tagger, folder, tmp_path):
    files_in(db, folder, 4)
    register(db, tmp_path, "outside.jpg")  # its folder is on the list (registered through it), so it counts for both
    client = make_client(db, tag=tagger)
    assert client.get(PREVIEW).json()["files"] == client.post(RUNS).json()["total"]


# ---- manual stepping: state machine, counts and failures -----------------------------------------------------------


def test_stepping_tags_each_file_and_the_run_finishes(db, tagger, folder):
    ids = files_in(db, folder, 3)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    manager = manager_of(client)
    assert manager.step() is True
    assert current(client)["done"] == 1 and current(client)["status"] == "running"
    assert step_all(manager) == 2
    body = current(client)
    assert (body["status"], body["done"], body["failed"], body["skipped"], body["queued"], body["running"], body["total"]) == ("finished", 3, 0, 0, 0, 0, 3)
    assert body["finishedAt"] is not None and body["startedAt"] is not None
    assert manager.step() is False  # nothing left
    assert FileRepository(db).pending_counts() == {}
    assert tagger.started == ids


def test_a_failed_file_is_recorded_with_its_message_stays_pending_and_the_run_goes_on(db, tagger, folder):
    ids = files_in(db, folder, 3)
    tagger.errors[ids[1]] = failing("That image could not be read")
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    step_all(manager_of(client))
    body = current(client)
    assert (body["status"], body["done"], body["failed"]) == ("finished", 2, 1)
    assert body["failures"] == [{"fileId": ids[1], "fileName": "f1.jpg", "message": "That image could not be read"}]
    assert FileRepository(db).get(ids[1]).status == "pending"


def test_an_unexpected_error_fails_that_file_with_a_plain_message_and_does_not_stop_the_run(db, tagger, folder):
    ids = files_in(db, folder, 2)
    tagger.errors[ids[0]] = RuntimeError("boom with details nobody needs")
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    step_all(manager_of(client))
    body = current(client)
    assert (body["done"], body["failed"], body["status"]) == (1, 1, "finished")
    assert body["failures"][0]["message"] == "Something went wrong tagging this file. Try it on its own to see the error"


def test_only_the_latest_twenty_failures_are_listed_newest_first(db, tagger, folder):
    ids = files_in(db, folder, 25)
    tagger.error_for_all = failing("Unreadable")
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    step_all(manager_of(client))
    body = current(client)
    assert body["failed"] == 25 and len(body["failures"]) == 20
    assert [f["fileId"] for f in body["failures"]] == ids[::-1][:20]


def test_pause_stops_new_files_and_resume_continues(db, tagger, folder):
    files_in(db, folder, 3)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    manager = manager_of(client)
    manager.step()
    assert client.post(f"{CURRENT}/pause").json()["status"] == "paused"
    assert manager.step() is False  # nothing is started while paused
    assert current(client)["done"] == 1 and current(client)["queued"] == 2
    assert client.post(f"{CURRENT}/resume").json()["status"] == "running"
    step_all(manager)
    assert current(client)["status"] == "finished"


def test_stop_skips_the_queued_files_and_ends_the_run(db, tagger, folder):
    files_in(db, folder, 4)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    manager = manager_of(client)
    manager.step()
    body = client.post(f"{CURRENT}/stop").json()
    assert (body["status"], body["done"], body["skipped"], body["queued"]) == ("stopped", 1, 3, 0)
    assert body["finishedAt"] is not None
    assert manager.step() is False
    assert FileRepository(db).pending_counts() == {1: 3}  # the skipped files are still pending


def test_a_paused_run_can_be_stopped(db, tagger, folder):
    files_in(db, folder, 2)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    client.post(f"{CURRENT}/pause")
    assert client.post(f"{CURRENT}/stop").json()["status"] == "stopped"


def test_current_keeps_showing_the_last_run_after_it_ends(db, tagger, folder):
    files_in(db, folder, 1)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    step_all(manager_of(client))
    assert current(client)["status"] == "finished"


@pytest.mark.parametrize(
    ("setup", "action", "detail"),
    [
        ([], "pause", "There is no run to pause"),
        ([], "resume", "There is no run to resume"),
        ([], "stop", "There is no run to stop"),
        (["start"], "resume", "The run is not paused"),
        (["start", "pause"], "pause", "The run is already paused"),
        (["start", "stop"], "pause", "There is no run to pause"),
        (["start", "stop"], "resume", "There is no run to resume"),
        (["start", "stop"], "stop", "There is no run to stop"),
    ],
)
def test_acting_on_a_run_in_the_wrong_state_is_a_409_and_changes_nothing(db, tagger, folder, setup, action, detail):
    files_in(db, folder, 2)
    client = make_client(db, tag=tagger)
    for step in setup:
        client.post(RUNS) if step == "start" else client.post(f"{CURRENT}/{step}")
    before = client.get(CURRENT).json()
    response = client.post(f"{CURRENT}/{action}")
    assert response.status_code == 409
    assert response.json()["detail"] == detail
    assert client.get(CURRENT).json() == before


def test_acting_on_a_finished_run_is_a_409(db, tagger, folder):
    files_in(db, folder, 1)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    step_all(manager_of(client))
    for action in ("pause", "resume", "stop"):
        assert client.post(f"{CURRENT}/{action}").status_code == 409
    assert current(client)["status"] == "finished"


# ---- the safety stop ---------------------------------------------------------------------------------------------------


def test_five_failures_in_a_row_that_will_not_get_better_pause_the_run_with_the_reason(db, tagger, folder):
    files_in(db, folder, 12)
    tagger.error_for_all = failing("Add your OpenRouter key in Settings", lasting=True)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    manager = manager_of(client)
    step_all(manager)
    body = current(client)
    assert (body["status"], body["failed"], body["queued"]) == ("paused", 5, 7)
    assert body["message"] == "The run was paused after 5 files in a row failed for a reason that trying more files will not fix: Add your OpenRouter key in Settings. Fix it, then resume"
    tagger.error_for_all = None
    assert client.post(f"{CURRENT}/resume").json()["message"] is None  # resuming clears it
    step_all(manager)
    assert current(client)["status"] == "finished"


def test_four_such_failures_then_a_success_do_not_pause_and_the_count_starts_again(db, tagger, folder):
    ids = files_in(db, folder, 13)
    for file_id in ids[:4] + ids[5:9]:
        tagger.errors[file_id] = failing("OpenRouter did not accept the key. Check it in Settings", lasting=True)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    step_all(manager_of(client))
    body = current(client)
    assert (body["status"], body["failed"], body["done"], body["message"]) == ("finished", 8, 5, None)


def test_a_failure_for_a_reason_about_one_file_in_the_middle_resets_the_count(db, tagger, folder):
    ids = files_in(db, folder, 12)
    for file_id in ids[:4] + ids[5:9]:
        tagger.errors[file_id] = failing("Offline", lasting=True)
    tagger.errors[ids[4]] = failing("That image could not be read")  # about this file only, so the run is not known to be stuck
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    step_all(manager_of(client))
    assert current(client)["status"] == "finished"


def test_many_failures_about_single_files_never_pause_the_run(db, tagger, folder):
    files_in(db, folder, 30)
    tagger.error_for_all = failing("That image could not be read")
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    step_all(manager_of(client))
    body = current(client)
    assert (body["status"], body["failed"], body["message"]) == ("finished", 30, None)


# ---- real threads ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("concurrency", [1, 2, 5])
def test_no_more_files_are_tagged_at_once_than_the_concurrency_setting(db, tagger, folder, started_managers, concurrency):
    files_in(db, folder, 12)
    tagger.gate = threading.Event()
    client = make_client(db, tag=tagger)
    client.patch("/api/tagging/options", json={"concurrency": concurrency})
    threaded(client, started_managers)
    client.post(RUNS)
    wait_until(lambda: tagger.active == concurrency, f"{concurrency} files in flight")
    time.sleep(0.15)  # long enough for a wrongly started extra file to show
    assert tagger.active == concurrency
    assert current(client)["running"] == concurrency
    tagger.gate.set()
    wait_until(lambda: current(client)["status"] == "finished", "the run to finish")
    assert tagger.max_active == concurrency
    assert current(client)["done"] == 12


def test_the_default_concurrency_is_two(db, tagger, folder, started_managers):
    files_in(db, folder, 6)
    tagger.gate = threading.Event()
    client = make_client(db, tag=tagger)
    threaded(client, started_managers)
    client.post(RUNS)
    wait_until(lambda: tagger.active == 2, "two files in flight")
    time.sleep(0.15)
    assert tagger.active == 2
    assert current(client)["concurrency"] == 2
    tagger.gate.set()
    wait_until(lambda: current(client)["status"] == "finished", "the run to finish")


def test_raising_the_concurrency_during_a_run_starts_more_files(db, tagger, folder, started_managers):
    files_in(db, folder, 10)
    tagger.gate = threading.Event()
    client = make_client(db, tag=tagger)
    client.patch("/api/tagging/options", json={"concurrency": 1})
    threaded(client, started_managers)
    client.post(RUNS)
    wait_until(lambda: tagger.active == 1, "one file in flight")
    client.patch("/api/tagging/options", json={"concurrency": 4})
    wait_until(lambda: tagger.active == 4, "four files in flight")
    assert current(client)["concurrency"] == 4
    tagger.gate.set()
    wait_until(lambda: current(client)["status"] == "finished", "the run to finish")
    assert tagger.max_active == 4


def test_lowering_the_concurrency_during_a_run_lets_the_running_files_finish_and_starts_no_more_until_there_is_room(db, tagger, folder, started_managers):
    files_in(db, folder, 10)
    tagger.gate = threading.Event()
    client = make_client(db, tag=tagger)
    client.patch("/api/tagging/options", json={"concurrency": 3})
    threaded(client, started_managers)
    client.post(RUNS)
    wait_until(lambda: tagger.active == 3, "three files in flight")
    client.patch("/api/tagging/options", json={"concurrency": 1})
    tagger.gate.set()  # all three in flight finish; the rest then go one at a time
    wait_until(lambda: current(client)["status"] == "finished", "the run to finish")
    assert current(client)["done"] == 10
    started_after = tagger.started[3:]
    assert len(started_after) == 7
    # With the gate open each later file is quick, but never two at the same moment once the three early ones are done.
    assert tagger.max_active == 3


def test_pause_lets_running_files_finish_and_save_but_starts_no_new_ones_and_resume_goes_on(db, tagger, folder, started_managers):
    ids = files_in(db, folder, 8)
    tagger.gate = threading.Event()
    client = make_client(db, tag=tagger)
    threaded(client, started_managers)
    client.post(RUNS)
    wait_until(lambda: tagger.active == 2, "two files in flight")
    assert client.post(f"{CURRENT}/pause").json()["status"] == "paused"
    tagger.gate.set()
    wait_until(lambda: tagger.active == 0 and len(tagger.finished) == 2, "the two files to finish")
    time.sleep(0.15)
    assert len(tagger.started) == 2  # none started after the pause
    body = current(client)
    assert (body["status"], body["done"], body["queued"], body["running"]) == ("paused", 2, 6, 0)
    assert FileRepository(db).get(ids[0]).status == "tagged"  # a file running at the pause was saved
    client.post(f"{CURRENT}/resume")
    wait_until(lambda: current(client)["status"] == "finished", "the run to finish")
    assert current(client)["done"] == 8


def test_stop_lets_running_files_finish_and_skips_the_rest(db, tagger, folder, started_managers):
    files_in(db, folder, 6)
    tagger.gate = threading.Event()
    client = make_client(db, tag=tagger)
    threaded(client, started_managers)
    client.post(RUNS)
    wait_until(lambda: tagger.active == 2, "two files in flight")
    body = client.post(f"{CURRENT}/stop").json()
    assert (body["status"], body["skipped"], body["running"]) == ("stopped", 4, 2)
    tagger.gate.set()
    wait_until(lambda: len(tagger.finished) == 2, "the two files to finish")
    wait_until(lambda: current(client)["done"] == 2, "the two files to be recorded")
    time.sleep(0.1)
    body = current(client)
    assert (body["status"], body["done"], body["skipped"], body["running"]) == ("stopped", 2, 4, 0)
    assert len(tagger.started) == 2


def test_no_file_is_taken_by_two_workers(db, tagger, folder, started_managers):
    ids = files_in(db, folder, 60)
    client = make_client(db, tag=tagger)
    client.patch("/api/tagging/options", json={"concurrency": 8})
    threaded(client, started_managers)
    client.post(RUNS)
    wait_until(lambda: current(client)["status"] == "finished", "the run to finish")
    assert sorted(tagger.started) == ids  # each exactly once


def test_the_safety_stop_works_with_real_threads_and_nothing_more_is_started(db, tagger, folder, started_managers):
    files_in(db, folder, 40)
    tagger.error_for_all = failing("Could not reach OpenRouter. Check the connection", lasting=True)
    client = make_client(db, tag=tagger)
    client.patch("/api/tagging/options", json={"concurrency": 1})
    threaded(client, started_managers)
    client.post(RUNS)
    wait_until(lambda: current(client)["status"] == "paused", "the safety stop")
    time.sleep(0.15)
    body = current(client)
    assert body["failed"] == 5 and body["queued"] == 35 and "Could not reach OpenRouter" in body["message"]
    assert len(tagger.started) == 5


def test_resuming_after_a_safety_stop_with_the_problem_still_there_stops_again_after_five_more(db, tagger, folder):
    files_in(db, folder, 20)
    tagger.error_for_all = failing("Offline", lasting=True)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    manager = manager_of(client)
    step_all(manager)
    client.post(f"{CURRENT}/resume")
    step_all(manager)
    body = current(client)
    assert (body["status"], body["failed"]) == ("paused", 10)


# ---- restart, recovery and shutdown ------------------------------------------------------------------------------------


def restarted(db, tagger):
    """What the next start of the app builds: a new manager over the same database, recovered."""
    client = make_client(db, tag=tagger)
    manager_of(client).recover()
    return client


def test_after_a_restart_with_auto_resume_off_an_interrupted_run_comes_back_paused(db, tagger, folder, started_managers):
    files_in(db, folder, 3)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    manager_of(client).step()
    client.patch("/api/tagging/options", json={"autoResume": False})
    again = restarted(db, tagger)
    body = current(again)
    assert body["status"] == "paused" and body["done"] == 1 and body["queued"] == 2
    assert body["message"] == "The app was restarted, so the run was paused. Resume it when you are ready"
    assert manager_of(again).step() is False
    assert again.post(f"{CURRENT}/resume").json()["status"] == "running"
    step_all(manager_of(again))
    assert current(again)["status"] == "finished"


def test_after_a_restart_a_paused_run_stays_paused_even_with_auto_resume_on(db, tagger, folder):
    files_in(db, folder, 3)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    client.post(f"{CURRENT}/pause")
    again = restarted(db, tagger)
    body = current(again)
    assert body["status"] == "paused" and body["message"] is None
    assert manager_of(again).step() is False


def test_after_a_restart_a_finished_or_stopped_run_is_left_alone(db, tagger, folder):
    files_in(db, folder, 2)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    client.post(f"{CURRENT}/stop")
    again = restarted(db, tagger)
    assert current(again)["status"] == "stopped"


def test_recovery_finishes_a_run_whose_last_file_was_recorded_just_before_the_stop(db, tagger, folder):
    files_in(db, folder, 1)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    db.execute("UPDATE tagging_run_items SET state = 'done'")  # recorded, but the run was never marked finished
    assert current(restarted(db, tagger))["status"] == "finished"


def test_a_restart_loses_only_the_files_in_flight_and_nothing_already_saved(db, tagger, folder):
    ids = files_in(db, folder, 5)
    client = make_client(db, tag=tagger)
    client.post(RUNS)
    manager = manager_of(client)
    manager.step()
    manager.step()
    db.execute("UPDATE tagging_run_items SET state = 'running' WHERE file_id = ?", (ids[2],))  # a crash in the middle of the third
    again = restarted(db, tagger)
    body = current(again)
    assert (body["status"], body["done"], body["queued"], body["running"]) == ("running", 2, 3, 0)  # a running run goes on by itself
    assert [FileRepository(db).get(i).status for i in ids[:2]] == ["tagged", "tagged"]
    step_all(manager_of(again))
    assert tagger.started == ids  # the first two are not asked again; the one that was in flight is, with the rest


def test_shutdown_does_not_wait_for_a_blocked_file_for_long_and_leaves_it_running(db, tagger, folder, started_managers):
    files_in(db, folder, 4)
    tagger.gate = threading.Event()
    client = make_client(db, tag=tagger)
    manager = threaded(client, started_managers)
    client.post(RUNS)
    wait_until(lambda: tagger.active == 2, "two files in flight")
    began = time.monotonic()
    manager.shutdown()
    assert time.monotonic() - began < 3  # the test manager waits 0.5 s
    body = current(client)
    assert (body["status"], body["running"], body["queued"]) == ("running", 2, 2)
    tagger.gate.set()  # let the stragglers end so no thread outlives the test
    wait_until(lambda: tagger.active == 0, "the stragglers to end")


def test_shutdown_starts_no_new_files(db, tagger, folder, started_managers):
    files_in(db, folder, 6)
    tagger.gate = threading.Event()
    client = make_client(db, tag=tagger)
    manager = threaded(client, started_managers)
    client.post(RUNS)
    wait_until(lambda: tagger.active == 2, "two files in flight")
    tagger.gate.set()
    manager.shutdown()
    count = len(tagger.started)
    time.sleep(0.15)
    assert len(tagger.started) == count
    assert manager.is_stopped()


def test_shutdown_with_nothing_running_returns_at_once(db, tagger, started_managers):
    client = make_client(db, tag=tagger)
    manager = threaded(client, started_managers)
    began = time.monotonic()
    manager.shutdown()
    assert time.monotonic() - began < 2


# ---- a file tagged by hand while a run is going ---------------------------------------------------------------------------


def test_tagging_a_file_by_hand_while_the_run_is_tagging_it_is_a_409(db, tagger, folder, started_managers):
    ids = files_in(db, folder, 3)
    tagger.gate = threading.Event()
    client = make_client(db, tag=tagger)
    threaded(client, started_managers)
    client.post(RUNS)
    wait_until(lambda: tagger.active == 2, "two files in flight")
    response = client.post(f"/api/tagging/files/{ids[0]}/tag")
    assert response.status_code == 409
    assert response.json()["detail"] == "That file is being tagged by the current run"
    tagger.gate.set()
    wait_until(lambda: current(client)["status"] == "finished", "the run to finish")


def test_tagging_a_file_by_hand_that_is_only_queued_or_not_in_the_run_goes_ahead(db, folder):
    ids = files_in(db, folder, 3)
    client = make_client(db)  # the real tagger, which has no key problem but no offered tags: its own plain 400 shows the request got through
    client.post(RUNS)
    assert client.post(f"/api/tagging/files/{ids[2]}/tag").status_code == 400  # queued, not running
    assert client.post("/api/tagging/files/999/tag").status_code == 404


# ---- startup ---------------------------------------------------------------------------------------------------------


def test_a_failure_while_recovering_is_logged_and_the_threads_still_start(db, tagger, caplog, started_managers):
    manager = manager_of(make_client(db, tag=tagger))
    started_managers.append(manager)

    def broken() -> None:
        raise RuntimeError("tagging tables are broken")

    manager.recover = broken  # type: ignore[method-assign]
    with caplog.at_level("ERROR"):
        manager.start_safely()  # must not raise
    assert "tagging tables are broken" in caplog.text
    assert manager._dispatcher is not None and manager._dispatcher.is_alive()


def test_a_failure_starting_the_threads_is_logged_and_swallowed(db, tagger, caplog):
    manager = manager_of(make_client(db, tag=tagger))

    def broken() -> None:
        raise RuntimeError("no threads for you")

    manager.start_threads = broken  # type: ignore[method-assign]
    with caplog.at_level("ERROR"):
        manager.start_safely()
    assert "no threads for you" in caplog.text


# ---- options ---------------------------------------------------------------------------------------------------------


def test_concurrency_and_auto_resume_have_defaults_and_are_kept(db):
    client = make_client(db)
    body = client.get("/api/tagging/options").json()
    assert (body["concurrency"], body["autoResume"]) == (2, True)
    body = client.patch("/api/tagging/options", json={"concurrency": 5, "autoResume": False}).json()
    assert (body["concurrency"], body["autoResume"]) == (5, False)
    options = TaggingOptionsRepository(db).get()
    assert (options.concurrency, options.auto_resume) == (5, False)


@pytest.mark.parametrize("bad", [0, 9, -1, 100])
def test_concurrency_is_one_to_eight_only(db, bad):
    client = make_client(db)
    assert client.patch("/api/tagging/options", json={"concurrency": 8}).status_code == 200
    response = client.patch("/api/tagging/options", json={"concurrency": bad})
    assert response.status_code == 400 and "At the same time" in response.json()["detail"]
    assert client.get("/api/tagging/options").json()["concurrency"] == 8


@pytest.mark.parametrize("bad", [True, False, "2", 2.5, None, 0, 9])
def test_concurrency_must_be_a_whole_number_from_one_to_eight(db, bad):
    client = make_client(db)
    response = client.patch("/api/tagging/options", json={"concurrency": bad})
    assert response.status_code == 400 and response.json()["detail"] == "At the same time must be between 1 and 8"
    assert client.get("/api/tagging/options").json()["concurrency"] == 2


def test_the_ends_of_the_concurrency_range_are_accepted(db):
    client = make_client(db)
    for good in (1, 8):
        assert client.patch("/api/tagging/options", json={"concurrency": good}).json()["concurrency"] == good


def test_a_wrongly_typed_concurrency_beside_good_options_changes_nothing(db):
    client = make_client(db)
    assert client.patch("/api/tagging/options", json={"maxTags": 3, "concurrency": True}).status_code == 400
    body = client.get("/api/tagging/options").json()
    assert (body["maxTags"], body["concurrency"]) == (5, 2)


@pytest.mark.parametrize("bad", ["yes", 1, 0, [True]])
def test_auto_resume_must_be_true_or_false(db, bad):
    client = make_client(db)
    response = client.patch("/api/tagging/options", json={"autoResume": bad})
    assert response.status_code == 400
    assert client.get("/api/tagging/options").json()["autoResume"] is True


def test_a_bad_concurrency_beside_good_options_changes_nothing(db):
    client = make_client(db)
    assert client.patch("/api/tagging/options", json={"maxTags": 3, "concurrency": 50}).status_code == 400
    body = client.get("/api/tagging/options").json()
    assert (body["maxTags"], body["concurrency"]) == (5, 2)


# ---- a run is cheap to read, however many files it has -------------------------------------------------------------------


def test_a_large_run_starts_and_reads_quickly(db, tagger, folder):
    folder_id = TaggingFolderRepository(db).add(str(folder)).id
    db.executemany(
        "INSERT INTO tagging_files (fingerprint, path, folder_id, size, kind, first_seen_at, status) VALUES (?, ?, ?, 1, 'image', 't', 'pending')",
        [(f"fp{i}", str(folder / f"{i}.jpg"), folder_id) for i in range(20000)],
    )
    client = make_client(db, tag=tagger)
    began = time.monotonic()
    assert client.post(RUNS).json()["total"] == 20000
    for _ in range(20):
        assert current(client)["queued"] == 20000
    assert time.monotonic() - began < 5


def test_the_run_manager_works_with_a_real_clock_and_a_new_database_connection(db, tagger, folder):
    files_in(db, folder, 1)
    manager = RunManager(db, TaggingOptionsRepository(db), tagger, SystemClock(), poll_seconds=0.02, shutdown_seconds=0.5)
    manager.start()
    assert manager.step() is True
    current_run = manager.current()
    assert current_run is not None and current_run.status == "finished"


# ---- which real tagging failures stop a run ------------------------------------------------------------------------------


def real_png_files(db, folder: Path, count: int) -> None:
    for i in range(count):
        write_png(folder / f"p{i}.png", 8, 8)
        register(db, folder, f"p{i}.png")


@requires_ffmpeg
@pytest.mark.parametrize(
    ("error", "stops"),
    [
        (OpenRouterError("OpenRouter did not accept the key. Check it in Settings", lasting=True), True),
        (OpenRouterError("OpenRouter does not know the model x/y. Check the model in Settings", lasting=True), True),
        (OpenRouterError("Could not reach OpenRouter. Check the connection", lasting=True), True),
        (OpenRouterError("OpenRouter answered 500. Try again, or check the model in Settings"), False),
        (OpenRouterRefused(), False),
        (ValueError("not json"), False),
    ],
)
def test_the_real_tagger_marks_which_openrouter_failures_will_not_get_better(db, folder, error, stops):
    real_png_files(db, folder, 8)
    tags = TagRepository(db)
    tags.create("rail", offered=True)
    client = make_client(db, FakeSend(error=error), tags=tags)
    client.post(RUNS)
    step_all(manager_of(client))
    body = current(client)
    assert (body["status"] == "paused") is stops
    assert body["failed"] == (5 if stops else 8)


def test_a_missing_key_stops_a_run_at_once_with_the_plain_message(db, folder):
    files_in(db, folder, 8)
    client = make_client(db, key=None)
    client.post(RUNS)
    step_all(manager_of(client))
    body = current(client)
    assert (body["status"], body["failed"]) == ("paused", 5)
    assert "Add your OpenRouter key in Settings" in body["message"]


def test_having_no_offered_tags_stops_a_run(db, folder):
    files_in(db, folder, 8)
    client = make_client(db)
    client.post(RUNS)
    step_all(manager_of(client))
    body = current(client)
    assert (body["status"], body["failed"]) == ("paused", 5)
    assert "Add some tags offered to the AI model first" in body["message"]


def test_unreadable_images_fail_one_by_one_and_never_stop_a_run(db, folder):
    files_in(db, folder, 8)  # the files do not exist on disk
    tags = TagRepository(db)
    tags.create("rail", offered=True)
    client = make_client(db, tags=tags)
    client.post(RUNS)
    step_all(manager_of(client))
    body = current(client)
    assert (body["status"], body["failed"]) == ("finished", 8)
    assert body["failures"][0]["message"] == "That image could not be read"
