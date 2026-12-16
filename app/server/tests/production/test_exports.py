from collector_server.production.picture_cache import PictureCache
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.production.api import build_router
from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.export_repository import ExportRepository
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository, RunRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService
from tests.production.helpers import FakePipelines

NOW = "2026-11-21T10:00:00+00:00"
LATER = "2026-11-21T11:00:00+00:00"


@pytest.fixture
def world(db, tmp_path):
    ensure_schema(db)
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    batch = batches.create("Saturday class", str(tmp_path), 1, [], "any", str(tmp_path / "out"), NOW)
    card = passes.create(batch.id, NOW)
    clock = {"now": NOW}
    exports = ExportRepository(db, lambda: clock["now"])
    service = ProductionService(batches, passes, logs, StageLibrary(build_registry()), FakePipelines(), lambda: NOW, str(tmp_path / "out"), ["local"], exports=exports, pictures=PictureCache(str(tmp_path / "cache")))
    app = FastAPI()
    app.include_router(build_router(service))

    class World:
        pass

    w = World()
    w.exports, w.passes, w.batch, w.card, w.clock, w.client = exports, passes, batch, card, clock, TestClient(app)
    w.service = service
    return w


def test_start_then_update_round_trips(world):
    record_id = world.exports.start(world.card.id, "abc", "Hello")
    world.clock["now"] = LATER
    world.exports.update(record_id, status="queued", media_id="m1", queue_id="q1", pipeline_id="p1", folder="f1", post_type="draft")
    record = world.exports.for_card(world.card.id)
    assert (record.status, record.media_id, record.queue_id, record.caption) == ("queued", "m1", "q1", "Hello")
    assert (record.created_at, record.updated_at) == (NOW, LATER)


def test_by_sha_ignores_unclear_and_failed(world):
    first = world.exports.start(world.card.id, "abc", "")
    world.exports.update(first, status="unclear")
    second = world.exports.start(world.card.id, "abc", "")
    world.exports.update(second, status="failed")
    assert world.exports.by_sha("abc") is None
    third = world.exports.start(world.card.id, "abc", "")
    world.exports.update(third, status="uploaded")
    assert world.exports.by_sha("abc").id == third


def test_for_card_returns_newest(world):
    world.exports.start(world.card.id, "one", "")
    newest = world.exports.start(world.card.id, "two", "")
    assert world.exports.for_card(world.card.id).id == newest
    assert world.exports.for_card(9999) is None


def test_delete_removes_a_record(world):
    record_id = world.exports.start(world.card.id, "abc", "")
    world.exports.delete(record_id)
    assert world.exports.for_card(world.card.id) is None


def test_list_all_has_batch_name_and_card_number(world):
    world.exports.start(world.card.id, "abc", "Hello")
    [record] = world.exports.list_all()
    assert (record.batch_name, record.card_number) == ("Saturday class", world.card.number)


def test_deleting_a_card_keeps_its_records_and_what_names_them(world):
    world.exports.start(world.card.id, "abc", "")
    world.passes.delete(world.card.id)
    [record] = world.exports.list_all()
    assert (record.card_id, record.batch_name, record.card_number) == (None, "Saturday class", world.card.number)


def test_a_later_card_of_the_same_batch_and_folder_finds_the_record(world):
    record_id = world.exports.start(world.card.id, "abc", "")
    world.exports.update(record_id, status="queued", queue_id="q1")
    world.passes.delete(world.card.id)  # what Run again does to the old run's cards
    newer = world.passes.create(world.batch.id, NOW)
    assert world.exports.for_card(newer.id).queue_id == "q1"


def test_mark_checked_turns_only_an_unclear_record_into_checked(world):
    record_id = world.exports.start(world.card.id, "abc", "")
    world.exports.mark_checked(world.card.id)
    assert world.exports.for_card(world.card.id).status == "uploading"
    world.exports.update(record_id, status="unclear")
    world.exports.mark_checked(world.card.id)
    assert world.exports.for_card(world.card.id).status == "checked"


def test_exports_endpoint_lists_records(world):
    record_id = world.exports.start(world.card.id, "abc", "Hello")
    world.exports.update(record_id, status="queued", queue_id="q1")
    body = world.client.get("/api/production/exports").json()
    assert len(body) == 1
    assert body[0]["status"] == "queued" and body[0]["queueId"] == "q1" and body[0]["batchName"] == "Saturday class"


def test_a_table_made_before_records_outlived_their_cards_is_upgraded(db):
    db.execute("CREATE TABLE production_batches (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, input_folder TEXT NOT NULL, steps TEXT NOT NULL, run_on TEXT NOT NULL DEFAULT 'any', output_root TEXT NOT NULL, created_at TEXT NOT NULL)")
    db.execute(
        "CREATE TABLE production_exports (id INTEGER PRIMARY KEY AUTOINCREMENT, card_id INTEGER NOT NULL, sha256 TEXT NOT NULL, status TEXT NOT NULL, media_id TEXT, queue_id TEXT, "
        "pipeline_id TEXT, folder TEXT, post_type TEXT, caption TEXT NOT NULL DEFAULT '', message TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    ensure_schema(db)
    columns = {row["name"] for row in db.query("PRAGMA table_info(production_exports)")}
    assert {"batch_id", "source_folder", "batch_name", "card_number"} <= columns


def test_a_new_record_is_a_post_with_no_post_ids_and_no_link(world):
    world.exports.start(world.card.id, "abc", "")
    record = world.exports.for_card(world.card.id)
    assert (record.kind, record.post_ids, record.replaces_id, record.replaced_media_id) == ("post", [], None, None)


def test_a_record_stores_the_post_ids_per_channel(world):
    record_id = world.exports.start(world.card.id, "abc", "")
    world.exports.update(record_id, status="queued", queue_id="q1", post_ids=[{"id": "p1", "integration": "i1"}, {"id": "p2", "integration": "i2"}])
    record = world.exports.for_card(world.card.id)
    assert [(post.id, post.integration) for post in record.post_ids] == [("p1", "i1"), ("p2", "i2")]


def test_a_replace_links_to_the_record_it_replaced_and_keeps_each_posts_state(world):
    first = world.exports.start(world.card.id, "one", "")
    world.exports.update(first, status="queued", media_id="m1", queue_id="q1", post_ids=[{"id": "p1", "integration": "i1"}])
    replace = world.exports.start(world.card.id, "two", "", kind="replace", replaces_id=first)
    world.exports.update(replace, status="queued", media_id="m2", queue_id="q1", post_states=[{"id": "p1", "replaced": True}])
    record = world.exports.for_card(world.card.id)
    assert (record.id, record.kind, record.replaces_id, record.replaced_media_id, record.media_id) == (replace, "replace", first, "m1", "m2")
    assert [(state.id, state.replaced) for state in record.post_states] == [("p1", True)]


def test_a_chain_of_replaces_always_finds_the_newest_record(world):
    first = world.exports.start(world.card.id, "one", "")
    world.exports.update(first, status="queued", media_id="m1", queue_id="q1")
    second = world.exports.start(world.card.id, "two", "", kind="replace", replaces_id=first)
    world.exports.update(second, status="queued", media_id="m2", queue_id="q1")
    third = world.exports.start(world.card.id, "three", "", kind="replace", replaces_id=second)
    world.exports.update(third, status="queued", media_id="m3", queue_id="q1")
    newer = world.passes.create(world.batch.id, NOW, folder=world.card.folder)
    for card_id in (world.card.id, newer.id):
        record = world.exports.for_card(card_id)
        assert (record.id, record.replaces_id, record.replaced_media_id) == (third, second, "m2")


def test_an_old_export_row_reads_as_a_post_with_no_post_ids(db):
    db.execute("CREATE TABLE production_batches (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, input_folder TEXT NOT NULL, steps TEXT NOT NULL, run_on TEXT NOT NULL DEFAULT 'any', output_root TEXT NOT NULL, created_at TEXT NOT NULL)")
    db.execute(
        "CREATE TABLE production_exports (id INTEGER PRIMARY KEY AUTOINCREMENT, card_id INTEGER NOT NULL, sha256 TEXT NOT NULL, status TEXT NOT NULL, media_id TEXT, queue_id TEXT, "
        "pipeline_id TEXT, folder TEXT, post_type TEXT, caption TEXT NOT NULL DEFAULT '', message TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    db.execute("INSERT INTO production_exports (card_id, sha256, status, media_id, queue_id, created_at, updated_at) VALUES (1, 'abc', 'queued', 'm1', 'q1', ?, ?)", (NOW, NOW))
    ensure_schema(db)
    [record] = ExportRepository(db, lambda: NOW).list_all()
    assert (record.kind, record.post_ids, record.replaces_id, record.queue_id, record.media_id) == ("post", [], None, "q1", "m1")


def test_export_endpoint_gives_the_cards_newest_record(world):
    first = world.exports.start(world.card.id, "one", "")
    world.exports.update(first, status="queued", media_id="m1", queue_id="q1")
    replace = world.exports.start(world.card.id, "two", "", kind="replace", replaces_id=first)
    world.exports.update(replace, status="uploaded", media_id="m2")
    body = world.client.get(f"/api/production/passes/{world.card.id}/export").json()
    assert (body["id"], body["kind"], body["replacesId"], body["replacedMediaId"], body["mediaId"]) == (replace, "replace", first, "m1", "m2")
    assert world.client.get("/api/production/passes/9999/export").status_code == 404


def test_a_board_card_carries_its_newest_export_record(world, db):
    run = RunRepository(db).create(world.batch.id, NOW)
    sent = world.passes.create(world.batch.id, NOW, run_id=run.id, folder="/in/sent")
    unsent = world.passes.create(world.batch.id, NOW, run_id=run.id, folder="/in/unsent")
    record_id = world.exports.start(sent.id, "abc", "Hello")
    world.exports.update(record_id, status="queued", media_id="m1")
    by_pass = {card["passId"]: card for card in world.client.get("/api/production/batches").json()}
    assert by_pass[sent.id]["lastExport"]["mediaId"] == "m1"
    assert by_pass[sent.id]["lastExport"]["status"] == "queued"
    assert by_pass[unsent.id]["lastExport"] is None


def _run_card(world, run_id: int, folder: str):
    return world.passes.create(world.batch.id, NOW, run_id=run_id, folder=folder)


def test_a_card_of_the_same_run_is_never_replaced_but_an_earlier_run_is(db, world):
    runs = RunRepository(db)
    first_run = runs.create(world.batch.id, NOW)
    second_run = runs.create(world.batch.id, NOW)
    earlier = _run_card(world, first_run.id, "/in/sat-1")
    same_run = _run_card(world, first_run.id, "/in/sat-1")
    later = _run_card(world, second_run.id, "/in/sat-1")
    world.exports.start(earlier.id, "abc", "")
    assert world.exports.for_card(same_run.id) is None  # a second card of the same run posts as new
    assert world.exports.for_card(later.id).card_id == earlier.id  # Run again replaces what the earlier run posted


def test_forgetting_a_card_leaves_nothing_for_the_next_card_to_replace(db, world):
    runs = RunRepository(db)
    first_run = runs.create(world.batch.id, NOW)
    second_run = runs.create(world.batch.id, NOW)
    deleted = _run_card(world, first_run.id, "/in/sat-1")
    world.exports.start(deleted.id, "abc", "")
    world.exports.forget_card(deleted.id)
    restarted = _run_card(world, second_run.id, "/in/sat-1")
    assert world.exports.for_card(restarted.id) is None


def test_run_again_keeps_the_record_of_a_card_its_run_removed(db, world):
    runs = RunRepository(db)
    first_run = runs.create(world.batch.id, NOW)
    second_run = runs.create(world.batch.id, NOW)
    old_card = _run_card(world, first_run.id, "/in/sat-1")
    world.exports.start(old_card.id, "abc", "")
    runs.delete_except(world.batch.id, second_run.id)  # Run again removes the older run's cards; their records stay
    restarted = _run_card(world, second_run.id, "/in/sat-1")
    assert world.exports.for_card(restarted.id).sha256 == "abc"


def test_forget_batch_removes_every_record_of_the_batch(world):
    world.exports.start(world.card.id, "abc", "")
    world.exports.forget_batch(world.batch.id)
    assert world.exports.for_card(world.card.id) is None


def test_forget_all_removes_every_record_and_counts_them(world):
    world.exports.start(world.card.id, "abc", "")
    world.exports.start(world.card.id, "def", "")
    assert world.exports.count_all() == 2
    assert world.exports.forget_all() == 2
    assert world.exports.count_all() == 0
    assert world.exports.for_card(world.card.id) is None


def test_forget_posted_is_refused_while_a_card_runs_and_forgets_nothing(world):
    world.exports.start(world.card.id, "abc", "")
    world.passes.update(world.card.id, status="running")
    with pytest.raises(RuntimeError, match="running"):
        world.service.forget_posted()
    assert world.exports.count_all() == 1
