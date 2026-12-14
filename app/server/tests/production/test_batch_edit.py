from collector_server.production.picture_cache import PictureCache
import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.errors import InvalidInputError
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService, StateError
from collector_server.production.stage_api import StageStep
from collector_server.shared.pipeline import PipelineRef
from tests.production.helpers import FakePipelines

NOW = "2026-11-17T10:00:00+00:00"
STEPS = [StageStep(key=k) for k in ["scan_folder", "order_clips", "limit_length", "join_pieces", "render_output"]]


@pytest.fixture
def parts(db, tmp_path):
    ensure_schema(db)
    inbox = tmp_path / "in"
    (inbox / "class-1").mkdir(parents=True)
    ((inbox / "class-1") / "a.mp4").write_bytes(b"x")
    pipelines = FakePipelines({1: PipelineRef(id=1, name="Join", enabled=True, steps=STEPS), 2: PipelineRef(id=2, name="Other", enabled=True, steps=STEPS), 3: PipelineRef(id=3, name="Off", enabled=False, steps=STEPS)})
    passes = PassRepository(db)
    service = ProductionService(BatchRepository(db), passes, LogRepository(db), StageLibrary(build_registry()), pipelines, lambda: NOW, str(tmp_path / "out"), ["local", "studio"], pictures=PictureCache(str(tmp_path / "cache")))
    batch = service.create_batch("Coach", str(inbox), 1, "local", None)
    return service, passes, batch


def test_the_pipeline_of_a_batch_can_be_changed(parts):
    service, passes, batch = parts
    for card in passes.for_batch(batch.id):
        passes.update(card.id, status="review")  # nothing waiting or running
    changed = service.update_batch(batch.id, None, None, pipeline_id=2)
    assert (changed.pipeline_id, changed.run_on) == (2, "local")


def test_a_batch_cannot_be_moved_to_another_worker_but_naming_its_own_is_fine(parts):
    service, passes, batch = parts
    for card in passes.for_batch(batch.id):
        passes.update(card.id, status="review")
    bound = service.create_batch("Bound", batch.input_folder, 1, "studio", None)
    for card in passes.for_batch(bound.id):
        passes.update(card.id, status="review")
    for other in ("local", "any", "studio2"):
        with pytest.raises(StateError, match="stays on the worker"):
            service.update_batch(bound.id, None, None, run_on=other)
    assert service.update_batch(bound.id, "Renamed", None, run_on="studio").run_on == "studio"
    assert service.update_batch(bound.id, None, None).run_on == "studio"


def test_a_pipeline_that_is_off_or_missing_is_refused(parts):
    service, passes, batch = parts
    for card in passes.for_batch(batch.id):
        passes.update(card.id, status="review")
    for bad in ({"pipeline_id": 3}, {"pipeline_id": 99}):
        with pytest.raises(InvalidInputError):
            service.update_batch(batch.id, None, None, **bad)
    assert service.update_batch(batch.id, None, None).pipeline_id == 1


def test_the_pipeline_cannot_change_while_a_card_is_waiting_or_running_but_the_name_can(parts):
    service, passes, batch = parts  # its card starts queued
    with pytest.raises(StateError, match="waiting or running"):
        service.update_batch(batch.id, None, None, pipeline_id=2)
    assert service.update_batch(batch.id, "Renamed", None).name == "Renamed"


def test_a_new_input_folder_starts_the_batch_again_on_that_folder(parts, tmp_path):
    service, passes, batch = parts
    for card in passes.for_batch(batch.id):
        passes.update(card.id, status="review")  # nothing waiting or running
    other = tmp_path / "other"
    (other / "class-2").mkdir(parents=True)
    ((other / "class-2") / "b.mp4").write_bytes(b"x")
    changed = service.update_batch(batch.id, None, None, input_folder=str(other))
    assert changed.input_folder == str(other)
    cards = passes.for_batch(changed.id)
    assert [card.folder for card in cards] == [str(other / "class-2")]
    assert all(card.status == "queued" for card in cards)  # auto run is on, so the new cards run


def test_a_new_input_folder_is_refused_while_a_card_is_waiting_or_running_and_nothing_changes(parts, tmp_path):
    service, passes, batch = parts  # its card starts queued
    other = tmp_path / "other"
    (other / "class-2").mkdir(parents=True)
    with pytest.raises(StateError, match="waiting or running"):
        service.update_batch(batch.id, None, None, input_folder=str(other))
    assert service.update_batch(batch.id, None, None).input_folder != str(other)  # no change: the batch is read back as it was


def test_a_new_input_folder_must_exist_and_stay_apart_from_the_output_folder(parts, tmp_path):
    service, passes, batch = parts
    for card in passes.for_batch(batch.id):
        passes.update(card.id, status="review")
    with pytest.raises(InvalidInputError, match="does not exist"):
        service.update_batch(batch.id, None, None, input_folder=str(tmp_path / "missing"))
    with pytest.raises(InvalidInputError, match="overlap"):
        service.update_batch(batch.id, None, None, input_folder=str(tmp_path))  # holds the output folder
    assert [card.folder for card in passes.for_batch(batch.id)] == [str(tmp_path / "in" / "class-1")]
