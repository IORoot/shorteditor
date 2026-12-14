from collector_server.production.picture_cache import PictureCache
import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService
from collector_server.shared.errors import InvalidInputError, NotFoundError, StateError
from tests.production.helpers import FakePipelines

NOW = "2026-11-26T10:00:00+00:00"


@pytest.fixture
def parts(db, tmp_path):
    ensure_schema(db)
    inbox = tmp_path / "in"
    inbox.mkdir()
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    service = ProductionService(batches, passes, logs, StageLibrary(build_registry()), FakePipelines(), lambda: NOW, str(tmp_path / "out"), ["local"], pictures=PictureCache(str(tmp_path / "cache")))
    batch = service.create_batch(name="Coach", input_folder=str(inbox), pipeline_id=1, run_on="any", output_root=None)
    [card] = passes.for_batch(batch.id)
    passes.update(card.id, status="review")  # a finished card can be edited; a queued one cannot
    return service, passes, card.id, batch.id


def test_reading_a_stage_gives_the_pipeline_value_the_card_value_and_the_merged_value(parts):
    service, _, card_id, _ = parts
    service.save_stage_settings(card_id, "limit_length", {"maxSeconds": 300})
    fields = service.stage_settings(card_id, "limit_length")["fields"]
    assert fields["maxSeconds"] == {"pipeline": 900.0, "card": 300.0, "merged": 300.0}
    assert fields["trimFrom"] == {"pipeline": "end", "card": None, "merged": "end"}


def test_saving_stores_only_the_changed_fields_and_keeps_the_earlier_ones(parts):
    service, _, card_id, _ = parts
    service.save_stage_settings(card_id, "limit_length", {"maxSeconds": 300})
    card = service.save_stage_settings(card_id, "limit_length", {"trimFrom": "start"})
    assert card.overrides == {"limit_length": {"maxSeconds": 300, "trimFrom": "start"}}


def test_a_bad_value_is_refused_with_the_field_named_and_nothing_is_stored(parts):
    service, passes, card_id, _ = parts
    with pytest.raises(InvalidInputError, match="maxSeconds"):
        service.save_stage_settings(card_id, "limit_length", {"maxSeconds": 0})
    assert passes.get(card_id).overrides == {}


def test_a_field_the_stage_does_not_have_is_refused_and_named(parts):
    service, passes, card_id, _ = parts
    with pytest.raises(InvalidInputError, match="nope"):
        service.save_stage_settings(card_id, "limit_length", {"nope": 1})
    assert passes.get(card_id).overrides == {}


def test_resetting_one_field_then_a_whole_stage_returns_the_pipeline_values(parts):
    service, _, card_id, _ = parts
    service.save_stage_settings(card_id, "limit_length", {"maxSeconds": 300, "trimFrom": "start"})
    card = service.reset_stage_settings(card_id, "limit_length", "maxSeconds")
    assert card.overrides == {"limit_length": {"trimFrom": "start"}}
    assert service.stage_settings(card_id, "limit_length")["fields"]["maxSeconds"]["merged"] == 900.0
    card = service.reset_stage_settings(card_id, "limit_length")
    assert card.overrides == {}
    assert service.stage_settings(card_id, "limit_length")["fields"]["trimFrom"]["merged"] == "end"


@pytest.mark.parametrize("status", ["queued", "running"])
def test_saving_or_resetting_is_refused_while_the_card_is_queued_or_running(parts, status):
    service, passes, card_id, _ = parts
    passes.update(card_id, status=status)
    with pytest.raises(StateError):
        service.save_stage_settings(card_id, "limit_length", {"maxSeconds": 300})
    with pytest.raises(StateError):
        service.reset_stage_settings(card_id, "limit_length")
    assert passes.get(card_id).overrides == {}


def test_a_stage_the_pipeline_does_not_have_is_not_found(parts):
    service, _, card_id, _ = parts
    with pytest.raises(NotFoundError):
        service.stage_settings(card_id, "apply_trims")


def test_a_new_run_of_the_folder_keeps_card_settings_but_not_one_run_fields(parts):
    service, passes, card_id, batch_id = parts
    service.save_stage_settings(card_id, "limit_length", {"maxSeconds": 300})
    passes.update(card_id, status="review", overrides={
        "limit_length": {"maxSeconds": 300, "use_stored_once": True},
        "order_clips": {"picks": [0]},
    })
    run = service.run_again(batch_id, None)
    [card] = passes.for_run(run.id)
    assert card.overrides == {"limit_length": {"maxSeconds": 300}}
