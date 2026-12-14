import threading

import pytest

from collector_server.production.queue import JobQueue
from collector_server.production.repositories import BatchRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.stage_api import StageStep
from collector_server.production.worker_store import StoredWorkers, WorkerSettings, WorkerStore

NOW = "2026-11-17T10:00:00+00:00"


class FakeWorker:
    def __init__(self, id):
        self.id = id


class Runner:
    """Stands in for PassRunner: claims the pass and waits until the test lets it finish."""

    def __init__(self, passes):
        self.passes = passes
        self.started = []
        self.gates = {}

    def run(self, pass_id, worker):
        self.passes.update(pass_id, only_if_status="queued", status="running")
        self.started.append((pass_id, worker.id))
        self.gates.setdefault(pass_id, threading.Event()).wait(5)
        self.passes.update(pass_id, status="review")

    def release(self, pass_id):
        self.gates.setdefault(pass_id, threading.Event()).set()


def mac(name):
    return WorkerSettings(name=name, addresses=["10.0.0.1"], ssh_user="andy", port=22, ffmpeg_path="/opt/homebrew/bin/ffmpeg", ffprobe_path="/opt/homebrew/bin/ffprobe")


@pytest.fixture
def env(db):
    ensure_schema(db)
    batches, passes = BatchRepository(db), PassRepository(db)
    store = WorkerStore(db)
    runner = Runner(passes)
    roster = StoredWorkers(store, build=lambda record: FakeWorker(record.id))

    def queue():
        return JobQueue(passes, batches, runner, roster, lambda: NOW)

    def add(run_on="any"):
        batch = batches.create("B", "/in", None, [StageStep(key="scan_folder")], run_on, "/out", NOW)
        return passes.create(batch.id, NOW).id

    return store, queue, add, runner, passes


def wait_started(runner, count):
    for _ in range(200):
        if len(runner.started) >= count:
            return
        threading.Event().wait(0.01)
    raise AssertionError("jobs did not start")


def test_any_uses_the_ssh_workers_in_the_order_they_are_listed_and_never_this_computer(env):
    store, queue_for, add, runner, _ = env
    first = store.add(mac("First")).id
    second = store.add(mac("Second")).id
    queue = queue_for()
    one, two, three = add(), add(), add()
    assert queue.tick() == [one, two]
    wait_started(runner, 2)
    assert dict(runner.started) == {one: first, two: second}
    assert queue.tick() == []  # both Macs are busy; This computer is not used instead
    for pass_id in (one, two, three):
        runner.release(pass_id)
    queue.wait_idle()


def test_any_uses_this_computer_when_there_are_no_ssh_workers(env):
    _, queue_for, add, runner, _ = env
    queue = queue_for()
    only = add()
    assert queue.tick() == [only]
    wait_started(runner, 1)
    assert runner.started == [(only, "local")]
    runner.release(only)
    queue.wait_idle()


def test_a_batch_pinned_to_an_ssh_worker_waits_for_it_and_is_not_moved_to_this_computer(env):
    store, queue_for, add, runner, passes = env
    mac_id = store.add(mac("Studio")).id
    queue = queue_for()
    busy = add(run_on=mac_id)
    waiting = add(run_on=mac_id)
    anywhere = add(run_on="local")
    assert queue.tick() == [busy, anywhere]
    wait_started(runner, 2)
    assert passes.get(waiting).status == "queued"
    runner.release(busy)
    queue.wait_idle()
    assert queue.tick() == [waiting]
    runner.release(waiting)
    runner.release(anywhere)
    queue.wait_idle()


def test_a_worker_added_while_the_queue_runs_is_used_without_a_restart(env):
    store, queue_for, add, runner, _ = env
    queue = queue_for()
    waiting = add()
    assert queue.tick() == [waiting]  # This computer takes it, as there is no SSH worker yet
    runner.release(waiting)
    queue.wait_idle()
    mac_id = store.add(mac("Added later")).id
    later = add()
    assert queue.tick() == [later]
    wait_started(runner, 2)
    assert runner.started[-1] == (later, mac_id)
    runner.release(later)
    queue.wait_idle()


def test_a_removed_worker_is_not_used_and_its_pinned_card_says_it_needs_a_new_worker(env):
    store, queue_for, add, _, passes = env
    mac_id = store.add(mac("Going")).id
    store.remove(mac_id)
    queue = queue_for()
    pinned = add(run_on=mac_id)
    assert queue.tick() == []
    assert passes.get(pinned).status == "blocked" and "removed" in passes.get(pinned).blocked_reason
