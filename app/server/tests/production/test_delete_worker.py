"""Deleting a worker: it leaves the fallback order, its process-on-worker batches switch to Fallback order, and anything whose files are on it is left alone."""
import pytest
from fastapi.testclient import TestClient

from collector_server.main import create_default_app
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.stage_api import StageStep
from collector_server.shared.database import Database
from tests.production.test_workers_api import WORKERS, add

NOW = "2026-12-16T10:00:00+00:00"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    client = TestClient(create_default_app())
    db = Database(str(tmp_path / "app.db"))
    ensure_schema(db)
    return client, BatchRepository(db), PassRepository(db), LogRepository(db)


def make(batches, passes, run_on, mode="process_on_worker", watching=False):
    batch = batches.create("B", "/in", None, [StageStep(key="scan_folder")], run_on, "/out", NOW, mode=mode, watching=watching)
    return batch.id, passes.create(batch.id, NOW).id


def test_deleting_a_worker_takes_it_out_of_the_order_and_switches_its_batches(env):
    client, batches, passes, logs = env
    first, gone, last = (add(client, name=name)["id"] for name in ("First", "Studio Mac", "Last"))
    switched, card = make(batches, passes, gone)
    other, other_card = make(batches, passes, last)
    anywhere, _ = make(batches, passes, "any", mode="normal")

    assert client.delete(f"{WORKERS}/{gone}").status_code == 204

    assert client.get(f"{WORKERS}/order").json()["ids"] == [first, last, "local"]
    assert [batches.get(i).run_on for i in (switched, other, anywhere)] == ["fallback", last, "any"]
    [line] = logs.for_pass(card, "pipeline")
    assert "Studio Mac" in line and "Fallback order" in line
    assert logs.for_pass(other_card, "pipeline") == []


def test_the_switch_stays_in_the_log_when_the_card_runs_again(env):
    client, batches, passes, logs = env
    gone = add(client, name="Studio Mac")["id"]
    _, card = make(batches, passes, gone)
    client.delete(f"{WORKERS}/{gone}")

    logs.clear(card)  # what a run does first
    logs.add_many(card, "pipeline", [(NOW, "Starting")])

    assert [("Studio Mac" in line) for line in logs.for_pass(card, "pipeline")] == [True, False]
    assert logs.for_pass(card, "ffmpeg") == []


def test_a_batch_whose_files_are_on_the_deleted_worker_is_not_moved_to_another(env):
    client, batches, passes, logs = env
    gone = add(client, name="Studio Mac")["id"]
    batch, card = make(batches, passes, gone, mode="normal", watching=True)

    client.delete(f"{WORKERS}/{gone}")

    kept = batches.get(batch)
    assert (kept.run_on, kept.mode, kept.watching) == (gone, "normal", False)
    [line] = logs.for_pass(card, "pipeline")
    assert "Studio Mac" in line and "not switched" in line


def test_a_part_from_before_cards_recorded_a_worker_is_tied_to_the_deleted_one(env):
    client, batches, passes, _ = env
    gone = add(client, name="Studio Mac")["id"]
    _, first = make(batches, passes, gone)
    part = passes.create(passes.get(first).batch_id, NOW).id
    passes.update(part, split_of=first, status="held")

    client.delete(f"{WORKERS}/{gone}")

    assert passes.get(part).worker_id == gone  # its clips were there, so it is blocked, not run somewhere without them
