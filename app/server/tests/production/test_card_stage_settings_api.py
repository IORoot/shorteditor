from collector_server.production.picture_cache import PictureCache
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.production.api import build_router
from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService
from tests.production.helpers import FakePipelines

NOW = "2026-11-26T10:00:00+00:00"
BASE = "/api/production/passes"


@pytest.fixture
def api(db, tmp_path):
    ensure_schema(db)
    inbox = tmp_path / "in"
    inbox.mkdir()
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    service = ProductionService(batches, passes, logs, StageLibrary(build_registry()), FakePipelines(), lambda: NOW, str(tmp_path / "out"), ["local"], pictures=PictureCache(str(tmp_path / "cache")))
    batch = service.create_batch(name="Coach", input_folder=str(inbox), pipeline_id=1, run_on="any", output_root=None)
    [card] = passes.for_batch(batch.id)
    passes.update(card.id, status="review")
    app = FastAPI()
    app.include_router(build_router(service))

    class Api:
        client = TestClient(app)
        card_id = card.id
        repo_passes = passes

        def url(self, stage="limit_length", tail=""):
            return f"{BASE}/{self.card_id}/stages/{stage}/settings{tail}"

    return Api()


def test_get_gives_the_pipeline_card_and_merged_value_per_visible_field_by_schema_name(api):
    api.client.put(api.url(), json={"changes": {"maxSeconds": 300}})
    body = api.client.get(api.url()).json()
    assert body["stage"] == "limit_length" and body["title"] == "Limit length"
    assert body["settingsSchema"]["properties"]["maxSeconds"]["title"] == "Max length (seconds)"
    assert body["fields"]["maxSeconds"] == {"pipeline": 900.0, "card": 300.0, "merged": 300.0}
    assert body["fields"]["trimFrom"] == {"pipeline": "end", "card": None, "merged": "end"}
    assert body["pipelineChanged"] is False


def test_the_card_value_wins_over_the_pipeline_value_when_a_run_reads_both(api):
    # the pipeline stores its settings under the schema's camelCase names, so the card's value must use the same names
    api.client.put(api.url(), json={"changes": {"maxSeconds": 300}})
    assert api.repo_passes.get(api.card_id).overrides == {"limit_length": {"maxSeconds": 300.0}}
    assert api.client.get(api.url()).json()["fields"]["maxSeconds"]["merged"] == 300.0


def test_put_saves_only_the_changed_fields_and_answers_the_pass(api):
    api.client.put(api.url(), json={"changes": {"maxSeconds": 300}})
    response = api.client.put(api.url(), json={"changes": {"trimFrom": "start"}})
    assert response.status_code == 200
    assert response.json()["overrides"] == {"limit_length": {"maxSeconds": 300.0, "trimFrom": "start"}}


def test_put_refuses_a_bad_value_with_422_and_names_the_field(api):
    response = api.client.put(api.url(), json={"changes": {"maxSeconds": 0}})
    assert response.status_code == 422
    assert "maxSeconds" in response.json()["detail"]
    assert api.repo_passes.get(api.card_id).overrides == {}


def test_put_refuses_a_field_the_stage_does_not_have(api):
    response = api.client.put(api.url(), json={"changes": {"nope": 1}})
    assert response.status_code == 422 and "nope" in response.json()["detail"]


def test_delete_one_field_then_the_whole_stage(api):
    api.client.put(api.url(), json={"changes": {"maxSeconds": 300, "trimFrom": "start"}})
    response = api.client.delete(api.url(tail="/maxSeconds"))
    assert response.status_code == 200
    assert response.json()["overrides"] == {"limit_length": {"trimFrom": "start"}}
    response = api.client.delete(api.url())
    assert response.status_code == 200 and response.json()["overrides"] == {}


def test_saving_while_the_card_runs_is_a_409(api):
    api.repo_passes.update(api.card_id, status="running")
    response = api.client.put(api.url(), json={"changes": {"maxSeconds": 300}})
    assert response.status_code == 409


def test_an_unknown_stage_is_a_404(api):
    assert api.client.get(api.url("apply_trims")).status_code == 404


def test_scan_folder_opens_with_its_visible_settings_too(api):
    body = api.client.get(api.url("scan_folder")).json()
    assert body["title"] == "Scan folder"
    assert body["fields"]["extensions"] == {"pipeline": ["mp4", "mov"], "card": None, "merged": ["mp4", "mov"]}
    assert "skipHiddenAndDuplicates" in body["fields"]


def test_pipeline_changed_is_true_only_when_the_card_ran_with_other_steps(api):
    body = api.client.get(api.url()).json()
    assert body["pipelineChanged"] is False
    api.repo_passes.update(api.card_id, steps_used=[{"key": "limit_length", "settings": {}, "enabled": True}])
    assert api.client.get(api.url()).json()["pipelineChanged"] is True


def test_the_board_card_names_each_pipeline_stage_by_its_key_so_every_stage_can_open(api):
    [card] = api.client.get("/api/production/batches").json()
    assert card["pipeline"][0] == "Scan folder"
    assert card["pipelineKeys"] == ["scan_folder", "order_clips", "limit_length", "join_pieces", "render_output"]
