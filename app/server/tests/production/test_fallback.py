"""A batch set to the fallback order: each card goes to the first worker in the order that is there and passes its check, else This computer."""
from types import SimpleNamespace

import pytest

from collector_server.production.queue import JobQueue
from collector_server.production.repositories import BatchRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.stage_api import StageStep
from collector_server.production.worker_store import FixedWorkers, StoredWorkers, WorkerStore
from collector_server.shared.worker import CHECK_OK, LocalWorker
from tests.production.helpers import requires_ffmpeg
from tests.production.test_process_on_worker import JOIN, NOW, SMALL, env, two_clips  # noqa: F401 - the runner's test environment
from tests.production.test_queue import BlockingRunner, wait_started
from tests.production.test_ssh_worker import fake_ssh  # noqa: F401 - used by env
from tests.production.test_worker_roster import mac


class Roster(FixedWorkers):
    """Two Macs and This computer. `down` fail their check; `flag` is what the stored result says, which can lag behind."""

    def __init__(self):
        super().__init__({name: LocalWorker(name) for name in ("a", "b", "local")})
        self.down, self.flag, self.checks = set(), set(), []

    def available(self, worker_id):
        return worker_id not in self.flag

    def limit(self, worker_id):
        return 1

    def check(self, worker_id):
        self.checks.append(worker_id)
        return worker_id not in self.down


@pytest.fixture
def queue_env(db, tmp_path):
    ensure_schema(db)
    batches, passes = BatchRepository(db), PassRepository(db)
    runner, roster = BlockingRunner(passes), Roster()
    queue = JobQueue(passes, batches, runner, roster, lambda: NOW)
    queue._room_on = lambda worker_id, need, exclude: True

    def add():
        batch = batches.create("B", str(tmp_path), None, [StageStep(key="scan_folder")], "fallback", str(tmp_path / "out"), NOW, mode="process_on_worker")
        return passes.create(batch.id, NOW).id

    yield SimpleNamespace(queue=queue, roster=roster, runner=runner, passes=passes, add=add)
    for card in list(runner.gates):
        runner.release(card)
    queue.wait_idle()


def started_on(env_, count):
    wait_started(env_.runner, count)
    return dict(env_.runner.started)


def test_a_card_skips_a_worker_that_fails_its_check(queue_env):
    queue_env.roster.down = {"a"}
    card = queue_env.add()
    assert queue_env.queue.tick() == [card]
    assert started_on(queue_env, 1) == {card: "b"}


def test_a_card_waits_for_a_busy_worker_rather_than_skipping_it(queue_env):
    first, second = queue_env.add(), queue_env.add()
    assert queue_env.queue.tick() == [first]
    assert started_on(queue_env, 1) == {first: "a"}
    assert queue_env.queue.tick() == []
    queue_env.runner.release(first)
    queue_env.queue.wait_idle()
    assert queue_env.queue.tick() == [second]
    assert started_on(queue_env, 2)[second] == "a"


def test_a_card_runs_on_this_computer_when_every_worker_is_away(queue_env):
    queue_env.roster.down = {"a", "b"}
    card = queue_env.add()
    assert queue_env.queue.tick() == [card]
    assert started_on(queue_env, 1) == {card: "local"}


def test_later_cards_move_on_when_a_worker_is_lost(queue_env):
    first, second = queue_env.add(), queue_env.add()
    queue_env.queue.tick()
    started_on(queue_env, 1)
    queue_env.roster.flag = {"a"}  # the connection dropped under the first card
    assert queue_env.queue.tick() == [second]
    assert started_on(queue_env, 2)[second] == "b"


def test_a_part_card_runs_where_the_first_cards_clips_are(queue_env):
    part = queue_env.add()
    first = queue_env.add()
    queue_env.passes.update(first, status="review")
    queue_env.passes.update(part, split_of=first, worker_id="b")
    assert queue_env.queue.tick() == [part]
    assert started_on(queue_env, 1) == {part: "b"}


def test_a_failed_check_is_not_hidden_by_a_later_ok_connection(db, tmp_path):
    ensure_schema(db)
    batches, passes = BatchRepository(db), PassRepository(db)
    store = WorkerStore(db, now=lambda: NOW)
    bad, good = store.add(mac("Bad FFmpeg")).id, store.add(mac("Good")).id

    class Checker:
        def check(self, worker_id):
            store.record_result(worker_id, CHECK_OK)  # the last thing recorded says ok, as after any connection
            return SimpleNamespace(result="program_not_found" if worker_id == bad else CHECK_OK)

    runner = BlockingRunner(passes)
    queue = JobQueue(passes, batches, runner, StoredWorkers(store, build=lambda record: LocalWorker(record.id), checker=Checker()), lambda: NOW)
    queue._room_on = lambda worker_id, need, exclude: True
    batch = batches.create("B", str(tmp_path), None, [StageStep(key="scan_folder")], "fallback", "/out", NOW, mode="process_on_worker")
    card = passes.create(batch.id, NOW).id
    assert queue.tick() == [card]
    wait_started(runner, 1)
    assert runner.started == [(card, good)]
    assert passes.get(card).status == "running"
    runner.release(card)
    queue.wait_idle()


@requires_ffmpeg
def test_a_fallback_card_on_this_computer_renders_the_nas_folders_without_copies(env):  # noqa: F811
    two_clips(env)
    batch = env.batches.create("B", str(env.inbox), None, [StageStep(key=k, settings=SMALL.get(k, {})) for k in JOIN], "fallback", str(env.out), NOW, mode="process_on_worker")
    card = env.passes.create(batch.id, NOW)
    env.runner.run(card.id, LocalWorker("local"))
    done = env.passes.get(card.id)
    assert done.status == "review", done.error
    assert done.output.path.startswith(str(env.out))
    assert not env.scratch.exists()
