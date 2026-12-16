"""Switching the worker of a process-on-worker batch that already exists, and the cards it has partly done on the old one."""
import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.errors import InvalidInputError
from collector_server.production.picture_cache import PictureCache
from collector_server.production.queue import _Reservation
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.service import ProductionService
from collector_server.production.stage_api import StageStep
from collector_server.shared.pipeline import PipelineRef
from tests.production.helpers import FakePipelines
from tests.production.test_fallback import queue_env, started_on  # noqa: F401
from tests.production.test_process_on_worker import NOW, env  # noqa: F401 - used by queue_env's module
from tests.production.test_ssh_worker import fake_ssh  # noqa: F401 - used by env

STEPS = [StageStep(key=k) for k in ["scan_folder", "order_clips", "join_pieces", "render_output"]]


@pytest.fixture
def rendering(db, queue_env, tmp_path):  # noqa: F811
    """A batch processed on worker a, its one card still queued, on a service that knows the same workers."""
    inbox = tmp_path / "in"
    (inbox / "class-1").mkdir(parents=True)
    (inbox / "class-1" / "a.mp4").write_bytes(b"x")
    service = ProductionService(BatchRepository(db), queue_env.passes, LogRepository(db), StageLibrary(build_registry()),
                                FakePipelines({1: PipelineRef(id=1, name="Join", enabled=True, steps=STEPS)}), lambda: NOW, str(tmp_path / "out"),
                                ["local", "a", "b"], pictures=PictureCache(str(tmp_path / "cache")))
    batch = service.create_batch("Render", str(inbox), 1, "a", None, mode="process_on_worker")
    return service, batch, queue_env.passes.for_batch(batch.id)[0].id


@pytest.mark.parametrize("choice", ["b", "fallback", "any", "a"])
def test_a_process_on_worker_batch_switches_worker_with_a_card_waiting(rendering, choice):
    service, batch, _ = rendering
    changed = service.update_batch(batch.id, "Renamed", None, run_on=choice)
    assert (changed.run_on, changed.name) == (choice, "Renamed")


@pytest.mark.parametrize("choice", ["local", "ghost"])
def test_a_process_on_worker_batch_cannot_switch_to_this_computer_or_an_unknown_worker(rendering, choice):
    service, batch, _ = rendering
    with pytest.raises(InvalidInputError):
        service.update_batch(batch.id, None, None, run_on=choice)


def test_a_waiting_card_starts_on_the_new_worker(rendering, queue_env):  # noqa: F811
    service, batch, card = rendering
    service.update_batch(batch.id, None, None, run_on="b")
    queue_env.queue.tick()
    assert started_on(queue_env, 1) == {card: "b"}


@pytest.mark.parametrize("choice", ["b", "any", "fallback"])
def test_a_part_card_stays_where_the_first_cards_clips_are(rendering, queue_env, choice):  # noqa: F811
    service, batch, first = rendering
    queue_env.passes.update(first, status="review")
    part = queue_env.passes.create(batch.id, NOW).id
    queue_env.passes.update(part, split_of=first, worker_id="a", status="held")
    service.update_batch(batch.id, None, None, run_on=choice)
    queue_env.passes.update(part, status="queued")
    queue_env.queue.tick()
    assert started_on(queue_env, 1) == {part: "a"}


def test_a_part_card_from_before_cards_recorded_a_worker_keeps_the_old_one(rendering, queue_env):  # noqa: F811
    service, batch, first = rendering
    queue_env.passes.update(first, status="review")
    part = queue_env.passes.create(batch.id, NOW).id
    queue_env.passes.update(part, split_of=first, status="held")
    service.update_batch(batch.id, None, None, run_on="b")
    assert queue_env.passes.get(part).worker_id == "a"


def test_a_restart_cleans_the_worker_a_card_ran_on_not_the_one_switched_to(rendering, queue_env, monkeypatch):  # noqa: F811
    service, batch, card = rendering
    queue_env.passes.update(card, status="running", worker_id="a")
    service.update_batch(batch.id, None, None, run_on="b")
    cleaned = []
    monkeypatch.setattr("collector_server.production.queue.RemoteFiles", lambda worker: None)
    monkeypatch.setattr("collector_server.production.queue.remove_or_owe", lambda ledger, disk, *rest: cleaned.append(disk))
    queue_env.queue.recover()
    assert cleaned and set(cleaned) == {"a"}


def test_a_split_run_again_on_another_worker_frees_the_old_workers_copies(queue_env, monkeypatch):  # noqa: F811
    first = queue_env.add()
    batch_id = queue_env.passes.get(first).batch_id
    part = queue_env.passes.create(batch_id, NOW).id
    queue_env.passes.update(part, split_of=first, worker_id="a", status="held")
    queue_env.queue._reserved[first] = _Reservation("a", 10, batch_id, "/work")
    cleaned = []
    monkeypatch.setattr("collector_server.production.queue.RemoteFiles", lambda worker: None)
    monkeypatch.setattr("collector_server.production.queue.remove_or_owe", lambda ledger, disk, root, folder, *rest: cleaned.append((disk, folder)))
    queue_env.roster.down = {"a"}

    queue_env.queue.tick()

    assert started_on(queue_env, 1) == {first: "b"}
    assert cleaned == [("a", f"/work/{batch_id}/{first}")]
