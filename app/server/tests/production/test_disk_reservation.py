import itertools
import threading

import pytest

from collector_server.production.queue import JobQueue
from collector_server.production.repositories import BatchRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.stage_api import StageStep
from collector_server.production.worker_store import FixedWorkers
from collector_server.shared.worker import SshWorker
from collector_server.shared.worker_files import LOCAL_FILES, RemoteFiles
from tests.production.test_queue import NOW, wait_started
from tests.production.test_ssh_worker import fake_ssh  # noqa: F401  (fake_ssh is a fixture)

WAITING = "not enough space on worker"


class Runner:
    """Stands in for PassRunner. A card runs until the test releases it, then ends with the status it is given, or raises."""

    def __init__(self, passes):
        self.passes = passes
        self.started = []
        self.gates = {}
        self.end = "review"
        self.error = None

    def run(self, pass_id, worker):
        self.passes.update(pass_id, only_if_status="queued", status="running")
        self.started.append(pass_id)
        self.gates.setdefault(pass_id, threading.Event()).wait(5)
        if self.error:
            raise self.error
        self.passes.update(pass_id, status=self.end)

    def release(self, pass_id):
        self.gates.setdefault(pass_id, threading.Event()).set()


def ssh_worker(worker_id):
    return SshWorker(worker_id, addresses=["up.example"], user="andy", port=22, ffmpeg_path="/opt/ffmpeg", ffprobe_path="/opt/ffprobe")


@pytest.fixture
def env(db, tmp_path, fake_ssh):  # noqa: F811
    ensure_schema(db)
    batches, passes = BatchRepository(db), PassRepository(db)
    runner = Runner(passes)
    numbers = itertools.count(1)

    def build(*worker_ids):
        workers = FixedWorkers({worker_id: ssh_worker(worker_id) for worker_id in worker_ids})
        return JobQueue(passes, batches, runner, workers, lambda: NOW)

    def add(run_on="ssh-1", input_bytes=0, mode="process_on_worker"):
        folder = tmp_path / f"in{next(numbers)}"
        folder.mkdir()
        if input_bytes:
            (folder / "clip.mp4").write_bytes(b"x" * input_bytes)
        batch = batches.create("B", str(folder), None, [StageStep(key="scan_folder")], run_on, str(tmp_path / "out"), NOW, mode=mode)
        return passes.create(batch.id, NOW).id

    return build, add, runner, passes, fake_ssh


def test_a_card_waits_with_a_message_while_free_space_minus_reservations_is_short(env):
    build, add, runner, passes, ssh = env
    ssh.free_space(1000)
    queue = build("ssh-1")
    card = add(input_bytes=1000)  # reserves 1500 bytes, more than the 1000 free
    assert queue.tick() == []
    assert runner.started == []
    waiting = passes.get(card)
    assert waiting.status == "queued"
    assert WAITING in (waiting.waiting_reason or "").lower()


def test_a_card_starts_when_free_space_covers_its_reservation_and_the_message_clears(env):
    build, add, runner, passes, ssh = env
    ssh.free_space(1500)
    queue = build("ssh-1")
    card = add(input_bytes=1000)  # reserves exactly 1500 bytes
    assert queue.tick() == [card]
    wait_started(runner, 1)
    assert passes.get(card).waiting_reason is None
    runner.release(card)
    queue.wait_idle()


def test_the_reservation_is_the_input_plus_half_rounded_up(env):
    build, add, runner, passes, ssh = env
    ssh.free_space(1000)
    queue = build("ssh-1")
    too_big = add(input_bytes=667)  # 667 + 50% is 1000.5, so 1001 bytes: short by one byte
    assert queue.tick() == []
    assert WAITING in (passes.get(too_big).waiting_reason or "").lower()
    passes.update(too_big, only_if_status="queued", status="failed")
    fits = add(input_bytes=666)  # 666 + 50% is 999 bytes
    assert queue.tick() == [fits]
    wait_started(runner, 1)
    runner.release(fits)
    queue.wait_idle()


def test_two_cards_on_one_worker_never_run_on_space_that_is_already_reserved(env):
    build, add, runner, passes, ssh = env
    ssh.free_space(700)
    queue = build("ssh-1")
    first, second = add(input_bytes=400), add(input_bytes=400)  # each reserves 600 of 700 bytes
    assert queue.tick() == [first]
    wait_started(runner, 1)
    assert queue.tick() == []  # the worker is busy; the second card is not started on the first's reservation
    runner.release(first)
    queue.wait_idle()
    assert queue.tick() == [second]  # only once the first card has ended and released its reservation
    wait_started(runner, 2)
    runner.release(second)
    queue.wait_idle()


@pytest.mark.parametrize("ending", ["review", "stopped", "failed", "raises"])
def test_a_card_that_ends_releases_its_reservation(env, ending):
    build, add, runner, passes, ssh = env
    ssh.free_space(700)
    queue = build("ssh-1")
    first = add(input_bytes=400)  # reserves 600 of 700 bytes
    second = add(input_bytes=400)
    assert queue.tick() == [first]
    wait_started(runner, 1)
    if ending == "raises":
        runner.error = RuntimeError("boom")
    else:
        runner.end = ending
    runner.release(first)
    queue.wait_idle()
    assert queue.tick() == [second]  # 700 free with no reservation left covers the second card's 600
    wait_started(runner, 2)
    runner.release(second)
    queue.wait_idle()


def test_a_restart_holds_no_reservations(env):
    build, add, runner, passes, ssh = env
    ssh.free_space(700)
    before = build("ssh-1")
    first = add(input_bytes=400)
    assert before.tick() == [first]
    wait_started(runner, 1)
    after = build("ssh-1")  # a new queue after a restart: nothing in memory from the old one
    second = add(input_bytes=400)
    assert after.tick() == [second]
    wait_started(runner, 2)
    runner.release(first)
    runner.release(second)
    before.wait_idle()
    after.wait_idle()


def test_a_normal_worker_batch_is_not_held_back_by_free_space(env):
    build, add, runner, passes, ssh = env
    ssh.free_space(0)
    queue = build("ssh-1")
    card = add(input_bytes=10_000, mode="normal")
    assert queue.tick() == [card]
    wait_started(runner, 1)
    runner.release(card)
    queue.wait_idle()


def test_the_free_space_of_a_worker_is_read_from_the_worker(tmp_path, fake_ssh):  # noqa: F811
    missing = str(tmp_path / "not" / "yet" / "made")
    worker = ssh_worker("ssh-1")
    assert RemoteFiles(worker).free(missing) == LOCAL_FILES.free(missing) > 0
    fake_ssh.free_space(4096)
    assert RemoteFiles(worker).free(missing) == 4096
