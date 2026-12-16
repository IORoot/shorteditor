from collector_server.production.picture_cache import PictureCache
import os

import pytest

from collector_server.production.batch_watch import BatchWatcher
from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.errors import InvalidInputError
from collector_server.production.models import BulkCreate
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService
from collector_server.production.stage_api import StageStep
from collector_server.shared.pipeline import PipelineRef
from tests.production.helpers import FakePipelines

DATE = r"^\d{4}-\d{2}-\d{2}_.+$"
STEPS = [StageStep(key=k) for k in ["scan_folder", "order_clips", "limit_length", "join_pieces", "render_output"]]
START = 1_800_000_000.0


class Clock:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now

    def advance(self, minutes):
        self.now += minutes * 60


@pytest.fixture
def world(db, tmp_path):
    ensure_schema(db)
    clock = Clock()
    batches, passes = BatchRepository(db), PassRepository(db)
    pipelines = FakePipelines({1: PipelineRef(id=1, name="Join", enabled=True, steps=STEPS)})
    service = ProductionService(batches, passes, LogRepository(db), StageLibrary(build_registry()), pipelines, lambda: "t", str(tmp_path / "out"), ["local"], clock=clock, pictures=PictureCache(str(tmp_path / "cache")))
    watcher = BatchWatcher(service, batches, passes, clock)

    class World:
        pass

    w = World()
    w.clock, w.batches, w.passes, w.service, w.watcher, w.pipelines = clock, batches, passes, service, watcher, pipelines
    w.parent = tmp_path / "collected"
    w.parent.mkdir()

    def folder(name, clips=2, age_minutes=60):
        base = w.parent / name
        base.mkdir(parents=True, exist_ok=True)
        for n in range(clips):
            (base / f"c{n}.mp4").write_bytes(b"x")
        when = START - age_minutes * 60
        for path in [base, *base.iterdir()]:
            os.utime(path, (when, when))
        return str(base)

    def make(**over):
        request = BulkCreate(**{"parent_folder": str(w.parent), "pattern": DATE, "pipeline_id": 1, "auto_run": True, "watching": True, **over})
        return service.create_batches(request).created[0]

    w.folder, w.make = folder, make
    w.cards = lambda batch: sorted(c.folder for c in passes.for_batch(batch.id))
    return w


def test_a_watching_batch_starts_with_the_folders_already_there_and_keeps_its_watch_settings(world):
    a = world.folder("2026-11-07_a")
    batch = world.make(watch_interval_minutes=7, watch_settle_minutes=3, watch_max_per_check=4)
    assert world.cards(batch) == [a]
    assert (batch.watching, batch.watch_interval_minutes, batch.watch_settle_minutes, batch.watch_max_per_check) == (True, 7, 3, 4)


def test_a_new_settled_folder_becomes_a_card_of_the_same_batch_not_a_new_batch(world):
    world.folder("2026-11-07_a")
    batch = world.make()
    b = world.folder("2026-11-14_b")
    result = world.watcher.check(batch.id)
    assert result.created == 1 and len(world.batches.list()) == 1
    assert b in world.cards(batch)
    assert {c.status for c in world.passes.for_batch(batch.id)} == {"queued"}


def test_with_auto_run_off_a_new_card_waits_held(world):
    world.folder("2026-11-07_a")
    batch = world.make(auto_run=False)
    world.folder("2026-11-14_b")
    world.watcher.check(batch.id)
    assert {c.status for c in world.passes.for_batch(batch.id)} == {"held"}


def test_a_folder_still_changing_waits_until_it_has_been_quiet_for_the_settle_time(world):
    world.folder("2026-11-07_a")
    batch = world.make(watch_settle_minutes=10)
    fresh = world.folder("2026-11-14_b", age_minutes=2)
    result = world.watcher.check(batch.id)
    assert result.created == 0 and result.waiting == [str(world.parent / "2026-11-14_b")]
    assert fresh not in world.cards(batch)
    world.clock.advance(20)
    assert world.watcher.check(batch.id).created == 1


def test_a_folder_with_no_videos_is_not_added(world):
    batch = world.make(watch_existing=False)
    (world.parent / "2026-11-14_empty").mkdir()
    assert world.watcher.check(batch.id).created == 0


def test_at_most_the_per_check_limit_is_added_and_the_rest_wait_for_the_next_check(world):
    batch = world.make(watch_max_per_check=2, watch_existing=False)
    for n in range(5):
        world.folder(f"2026-11-0{n + 1}_x")
    assert world.watcher.check(batch.id).created == 2
    assert world.watcher.check(batch.id).created == 2
    assert world.watcher.check(batch.id).created == 1
    assert len(world.cards(batch)) == 5


def test_without_the_existing_folders_they_are_skipped_for_good_and_only_new_ones_are_added(world):
    old = world.folder("2026-11-07_old")
    batch = world.make(watch_existing=False)
    assert world.cards(batch) == []
    new = world.folder("2026-11-14_new")
    world.watcher.check(batch.id)
    assert world.cards(batch) == [new] and old not in world.cards(batch)


def test_a_folder_whose_card_was_deleted_is_picked_up_again_by_the_watch(world):
    a = world.folder("2026-11-07_a")
    batch = world.make(auto_run=False)
    [card] = world.passes.for_batch(batch.id)
    world.service.card_action(card.id, "delete")
    assert world.cards(batch) == []
    world.watcher.check(batch.id)  # deleting the card forgot the folder, so the watch adds it again
    assert world.cards(batch) == [a]


def test_tick_checks_only_watching_batches_whose_interval_has_passed(world):
    world.folder("2026-11-07_a")
    watching = world.make(watch_interval_minutes=5)
    world.folder("2026-11-14_b")
    assert world.watcher.tick() == [watching.id]      # never checked: due
    world.clock.advance(2)
    world.folder("2026-11-21_c")
    assert world.watcher.tick() == []                  # 2 of 5 minutes
    world.clock.advance(4)
    assert world.watcher.tick() == [watching.id]
    assert len(world.cards(watching)) == 3


def test_a_batch_that_is_not_watching_is_never_checked(world):
    world.folder("2026-11-07_a")
    plain = world.make(watching=False)
    world.folder("2026-11-14_b")
    assert world.watcher.tick() == [] and len(world.cards(plain)) == 1


def test_a_batch_is_paused_while_its_pipeline_is_off(world):
    batch = world.make(watch_existing=False)
    world.folder("2026-11-14_b")
    world.pipelines.pipelines[1] = PipelineRef(id=1, name="Join", enabled=False, steps=STEPS)
    assert world.watcher.check(batch.id).created == 0
    world.pipelines.pipelines[1] = PipelineRef(id=1, name="Join", enabled=True, steps=STEPS)
    assert world.watcher.check(batch.id).created == 1


def test_watching_can_be_switched_on_later_and_starts_from_now_not_from_folders_that_were_deleted(world):
    a = world.folder("2026-11-07_a")
    batch = world.make(watching=False)
    [card] = world.passes.for_batch(batch.id)
    world.service.card_action(card.id, "delete")
    world.service.update_batch(batch.id, None, None, watching=True)
    world.watcher.check(batch.id)
    assert a not in world.cards(batch)
    b = world.folder("2026-11-14_b")
    world.watcher.check(batch.id)
    assert b in world.cards(batch)


def test_the_watch_settings_can_be_changed_and_are_checked(world):
    world.folder("2026-11-07_a")
    batch = world.make()
    changed = world.service.update_batch(batch.id, None, None, watch_interval_minutes=15, watch_settle_minutes=0, watch_max_per_check=3)
    assert (changed.watch_interval_minutes, changed.watch_settle_minutes, changed.watch_max_per_check) == (15, 0, 3)
    for bad in ({"watch_interval_minutes": 0}, {"watch_interval_minutes": 2000}, {"watch_settle_minutes": -1}, {"watch_max_per_check": 0}, {"watch_max_per_check": 500}):
        with pytest.raises(InvalidInputError):
            world.service.update_batch(batch.id, None, None, **bad)


def test_only_a_batch_made_from_subfolders_can_watch(world):
    world.folder("2026-11-07_a")
    one_folder = world.make(watching=False, ignore_subfolders=True)
    with pytest.raises(InvalidInputError, match="subfolders"):
        world.service.update_batch(one_folder.id, None, None, watching=True)
    with pytest.raises(InvalidInputError, match="subfolders"):
        world.make(ignore_subfolders=True)


def test_the_batch_list_says_how_a_watching_batch_is_doing(world):
    world.folder("2026-11-07_a")
    batch = world.make(watch_settle_minutes=10)
    [item] = world.service.batch_list()
    assert (item.watching, item.watch_line) == (True, "Watching · not checked yet")
    world.folder("2026-11-14_b", age_minutes=2)
    world.watcher.check(batch.id)
    assert world.service.batch_list()[0].watch_line == "Watching · waiting for 2026-11-14_b to settle"
    world.clock.advance(30)
    world.watcher.check(batch.id)
    assert world.service.batch_list()[0].watch_line == "Watching · checks every 5 min"


def test_a_watching_batch_can_start_in_a_folder_with_nothing_in_it_yet(world):
    batch = world.make()  # watch_existing is on by default, and there is nothing there
    assert world.cards(batch) == [] and batch.watching is True
    new = world.folder("2026-11-14_b")
    world.watcher.check(batch.id)
    assert world.cards(batch) == [new]


def test_check_now_looks_at_the_folder_straight_away_and_reports_what_it_did(world):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from collector_server.production.api import build_router

    batch = world.make()
    fresh = world.folder("2026-11-08_fresh")  # new, settled, and not yet looked at by the watch
    client = TestClient(FastAPI())
    client.app.include_router(build_router(world.service, world.watcher.check))
    body = client.post(f"/api/production/batches/{batch.id}/check").json()
    assert body == {"created": 1, "waiting": [], "error": None}
    assert world.cards(batch) == [fresh]


def test_check_now_is_refused_for_a_batch_that_is_not_watching_and_unavailable_without_a_watcher(world):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from collector_server.production.api import build_router

    world.folder("2026-11-07_plain")
    plain = world.make(watching=False)
    client = TestClient(FastAPI())
    client.app.include_router(build_router(world.service, world.watcher.check))
    assert client.post(f"/api/production/batches/{plain.id}/check").status_code == 409
    bare = TestClient(FastAPI())
    bare.app.include_router(build_router(world.service))
    assert bare.post(f"/api/production/batches/{plain.id}/check").status_code == 503


def test_add_now_adds_a_folder_that_is_still_changing(world):
    batch = world.make(auto_run=False)  # starts empty, so the folder below is new to the watch
    fresh = world.folder("2026-11-08_fresh", age_minutes=1)  # changed a minute ago: still settling
    result = world.watcher.check(batch.id)
    assert result.waiting == [str(world.parent / "2026-11-08_fresh")] and world.cards(batch) == []
    assert world.watcher.check(batch.id, add_now=frozenset({fresh})).created == 1
    assert world.cards(batch) == [fresh]


def test_process_now_adds_one_waiting_folder_and_leaves_the_others_waiting(world):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from collector_server.production.api import build_router

    batch = world.make(auto_run=False)
    one = world.folder("2026-11-08_one", age_minutes=1)
    two = world.folder("2026-11-08_two", age_minutes=1)
    client = TestClient(FastAPI())
    client.app.include_router(build_router(world.service, world.watcher.check))
    assert sorted(client.post(f"/api/production/batches/{batch.id}/check").json()["waiting"]) == sorted([one, two])
    body = client.post(f"/api/production/batches/{batch.id}/process", params={"folder": one}).json()
    assert body["created"] == 1 and body["waiting"] == [two]
    assert world.cards(batch) == [one]


def test_a_folder_with_no_card_that_leaves_the_input_folder_is_forgotten(world, tmp_path):
    batch = world.make(auto_run=False, watch_existing=False) if False else world.make(auto_run=False)
    folder = world.folder("2026-11-08_a")
    world.watcher.check(batch.id)
    [card] = world.passes.for_batch(batch.id)
    world.passes.delete(card.id)  # no card, but the record is left behind
    os.rename(folder, tmp_path / "away")
    world.watcher.check(batch.id)
    assert folder not in world.batches.seen(batch.id)
    os.rename(tmp_path / "away", folder)
    world.watcher.check(batch.id)
    assert world.cards(batch) == [folder]


def test_a_processed_folder_moved_away_and_back_does_not_get_a_second_card(world, tmp_path):
    batch = world.make(auto_run=False)
    folder = world.folder("2026-11-08_a")
    world.watcher.check(batch.id)
    os.rename(folder, tmp_path / "away")
    world.watcher.check(batch.id)
    os.rename(tmp_path / "away", folder)
    world.watcher.check(batch.id)
    assert world.cards(batch) == [folder]


@pytest.mark.parametrize("checked_while_gone", [True, False])
def test_a_different_folder_under_a_processed_name_gets_a_new_card(world, tmp_path, checked_while_gone):
    batch = world.make(auto_run=False)
    folder = world.folder("2026-11-08_a")
    world.watcher.check(batch.id)
    os.rename(folder, tmp_path / "old")
    if checked_while_gone:
        world.watcher.check(batch.id)
    world.folder("2026-11-08_a")
    assert world.watcher.check(batch.id).created == 1
    assert world.cards(batch) == [folder, folder]
    assert world.watcher.check(batch.id).created == 0


def test_an_input_folder_that_cannot_be_read_forgets_nothing(world, tmp_path):
    batch = world.make(auto_run=False)
    folder = world.folder("2026-11-08_a")
    world.watcher.check(batch.id)
    [card] = world.passes.for_batch(batch.id)
    world.passes.delete(card.id)
    os.rename(world.parent, tmp_path / "unplugged")
    assert world.watcher.check(batch.id).error
    assert folder in world.batches.seen(batch.id)


def test_check_now_reads_a_process_on_worker_batch_from_the_nas_not_the_worker(world, monkeypatch):
    world.folder("2026-11-07_a")
    batch = world.make()
    world.batches.update(batch.id, mode="process_on_worker", run_on="studio")  # its folders stay on the NAS; only the render is on the worker
    read_from = []
    real = world.service.scan_folders

    def record(run_on, *args, **kwargs):
        read_from.append(run_on)
        return real("any", *args, **kwargs)  # the test machine has no worker named studio

    monkeypatch.setattr(world.service, "scan_folders", record)
    world.watcher.check(batch.id)
    assert read_from == ["any"]


def test_check_now_reads_a_normal_batch_from_its_own_worker(world, monkeypatch):
    world.folder("2026-11-07_a")
    batch = world.make()
    world.batches.update(batch.id, run_on="studio")  # a normal batch's folders are on its worker's disk
    read_from = []
    real = world.service.scan_folders

    def record(run_on, *args, **kwargs):
        read_from.append(run_on)
        return real("local", *args, **kwargs)

    monkeypatch.setattr(world.service, "scan_folders", record)
    world.watcher.check(batch.id)
    assert read_from == ["studio"]
