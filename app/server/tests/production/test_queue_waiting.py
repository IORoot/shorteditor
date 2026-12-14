from datetime import datetime, timedelta

import pytest

from collector_server.production.queue import JobQueue
from collector_server.production.repositories import BatchRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.stage_api import StageStep
from tests.production.test_queue import BlockingRunner, FakeWorker, NOW, wait_started


class Clock:
    def __init__(self):
        self.now = NOW

    def at(self, seconds):
        self.now = (datetime.fromisoformat(NOW) + timedelta(seconds=seconds)).isoformat()


class FakeRoster:
    """SSH workers as the queue sees them. A worker can go away (its last check or connection failed); a check finds out
    whether it is back. Every check is recorded, so the 60-second rule can be seen."""

    def __init__(self, clock, *worker_ids):
        self.clock, self.worker_ids = clock, list(worker_ids)
        self.reachable = {worker_id: True for worker_id in worker_ids}  # what is true on the worker
        self.answer = {worker_id: True for worker_id in worker_ids}  # what the last check or connection found
        self.checked = {}
        self.checks = []

    def lost(self, worker_id):
        self.reachable[worker_id] = self.answer[worker_id] = False
        self.checked[worker_id] = self.clock.now

    def ids(self):
        return list(self.worker_ids)

    def label(self, worker_id):
        return worker_id

    def has(self, worker_id):
        return worker_id in self.worker_ids

    def candidates(self, run_on):
        if run_on == "any":
            return list(self.worker_ids)
        return [run_on] if self.has(run_on) else []

    def worker(self, worker_id):
        return FakeWorker(worker_id)

    def available(self, worker_id):
        return self.answer[worker_id]

    def checked_at(self, worker_id):
        return self.checked.get(worker_id)

    def check(self, worker_id):
        self.checks.append((worker_id, self.clock.now))
        self.answer[worker_id] = self.reachable[worker_id]
        self.checked[worker_id] = self.clock.now


@pytest.fixture
def env(db):
    ensure_schema(db)
    clock = Clock()
    batches, passes = BatchRepository(db), PassRepository(db)
    runner = BlockingRunner(passes)

    def build(roster):
        return JobQueue(passes, batches, runner, roster, lambda: clock.now), roster

    def add(run_on="any"):
        batch = batches.create("B", "/in", None, [StageStep(key="scan_folder")], run_on, "/out", NOW)
        return passes.create(batch.id, NOW).id

    return clock, build, add, runner, passes


def test_a_card_for_a_worker_that_is_away_waits_and_starts_after_the_next_check(env):
    clock, build, add, runner, passes = env
    queue, roster = build(FakeRoster(clock, "mac"))
    roster.lost("mac")
    waiting = add(run_on="mac")
    assert queue.tick() == []
    assert (passes.get(waiting).status, passes.get(waiting).waiting_worker) == ("queued", "mac")
    roster.reachable["mac"] = True
    clock.at(60)
    assert queue.tick() == [waiting]
    assert roster.checks == [("mac", clock.now)]
    wait_started(runner, 1)
    runner.release(waiting)
    queue.wait_idle()


def test_checks_happen_every_60_seconds_only_while_a_card_waits_for_the_worker(env):
    clock, build, add, _, _ = env
    queue, roster = build(FakeRoster(clock, "mac", "spare"))
    roster.lost("mac")
    add(run_on="mac")
    for seconds in (59, 60, 90, 120):
        clock.at(seconds)
        queue.tick()
    assert [at for worker, at in roster.checks if worker == "mac"] == [
        (datetime.fromisoformat(NOW) + timedelta(seconds=60)).isoformat(),
        (datetime.fromisoformat(NOW) + timedelta(seconds=120)).isoformat(),
    ]
    assert not any(worker == "spare" for worker, _ in roster.checks)  # nothing waits for it


def test_a_check_now_lets_the_waiting_card_start_on_the_next_tick(env):
    clock, build, add, runner, _ = env
    queue, roster = build(FakeRoster(clock, "mac"))
    roster.lost("mac")
    waiting = add(run_on="mac")
    queue.tick()
    roster.reachable["mac"] = True
    clock.at(5)
    roster.check("mac")  # what Check now does: one check, at once
    assert queue.tick() == [waiting]
    assert roster.checks == [("mac", clock.now)]
    runner.release(waiting)
    queue.wait_idle()


def test_any_waits_while_every_ssh_worker_is_away_and_names_the_first(env):
    clock, build, add, _, passes = env
    queue, roster = build(FakeRoster(clock, "studio", "laptop"))
    roster.lost("studio")
    roster.lost("laptop")
    waiting = add(run_on="any")
    assert queue.tick() == []
    assert passes.get(waiting).waiting_worker == "studio"


def test_any_uses_a_worker_that_is_there_while_another_is_away(env):
    clock, build, add, runner, passes = env
    queue, roster = build(FakeRoster(clock, "studio", "laptop"))
    roster.lost("studio")
    started = add(run_on="any")
    assert queue.tick() == [started]
    wait_started(runner, 1)
    assert runner.started == [(started, "laptop")]
    assert passes.get(started).waiting_worker is None
    runner.release(started)
    queue.wait_idle()


def test_a_card_pinned_to_a_removed_worker_is_blocked_and_says_it_needs_a_new_worker(env):
    clock, build, add, _, passes = env
    queue, _ = build(FakeRoster(clock, "studio"))
    stranded = add(run_on="ghost")
    assert queue.tick() == []
    blocked = passes.get(stranded)
    assert blocked.status == "blocked"
    assert "removed" in blocked.blocked_reason and "Run on" in blocked.blocked_reason
    assert blocked.blocked_reason.startswith("Needs a new worker")
