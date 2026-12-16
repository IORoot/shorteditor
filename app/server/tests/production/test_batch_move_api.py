import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.production.api import build_router
from collector_server.production.output_paths import folder_name
from collector_server.production.service import ProductionService
from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.picture_cache import PictureCache
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.worker_store import FixedWorkers
from collector_server.shared.worker_files import LOCAL_FILES
from tests.production.helpers import FakePipelines
from tests.production.test_batch_move import DiskWorker, NOW, STEPS, make_normal_batch, nas_output


@pytest.fixture
def api(db, tmp_path):
    ensure_schema(db)
    mac, pc = DiskWorker("mac"), DiskWorker("pc")
    service = ProductionService(BatchRepository(db), PassRepository(db), LogRepository(db), StageLibrary(build_registry()), FakePipelines(), lambda: NOW,
                                str(tmp_path / "out"), pictures=PictureCache(str(tmp_path / "cache")), workers=FixedWorkers({"mac": mac, "pc": pc}),
                                final_root=str(tmp_path / "nas" / "final"))
    app = FastAPI()
    app.include_router(build_router(service))
    return TestClient(app), service, mac, pc, tmp_path


def test_a_normal_batch_plan_reports_the_files_and_bytes_and_copies_nothing(api):
    client, service, mac, pc, tmp_path = api
    batch, _, _, _ = make_normal_batch(service, tmp_path)

    response = client.post(f"/api/production/batches/{batch.id}/move/plan", json={"runOn": "pc", "outputRoot": str(nas_output(tmp_path))})

    assert response.status_code == 200
    assert response.json() == {"count": 2, "totalBytes": 65, "spaceNeeded": 72}
    assert mac.copies == [] and pc.copies == []
    assert client.get(f"/api/production/batches/{batch.id}").json()["batch"]["mode"] == "normal"


def test_a_normal_batch_moves_to_a_worker_through_the_api(api):
    client, service, _, _, tmp_path = api
    batch, _, _, _ = make_normal_batch(service, tmp_path)

    response = client.post(f"/api/production/batches/{batch.id}/move", json={"runOn": "pc", "outputRoot": str(nas_output(tmp_path))})

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "process_on_worker" and body["runOn"] == "pc"
    assert body["inputFolder"] == str(nas_output(tmp_path) / folder_name(batch) / "source")


def test_a_worker_batch_plans_and_moves_back_to_worker_folders(api):
    client, service, _, _, tmp_path = api
    batch, _, _, _ = make_normal_batch(service, tmp_path)
    assert client.post(f"/api/production/batches/{batch.id}/move", json={"runOn": "pc", "outputRoot": str(nas_output(tmp_path))}).status_code == 200
    back_in, back_out = tmp_path / "mac" / "back", tmp_path / "mac" / "back-out"
    back_in.mkdir(parents=True)
    move = {"runOn": "mac", "inputFolder": str(back_in), "outputRoot": str(back_out)}

    plan = client.post(f"/api/production/batches/{batch.id}/move/plan", json=move)
    assert plan.status_code == 200 and plan.json()["count"] == 2
    assert not back_out.exists()

    moved = client.post(f"/api/production/batches/{batch.id}/move", json=move)
    assert moved.status_code == 200
    assert moved.json()["mode"] == "normal" and moved.json()["runOn"] == "mac"


def test_a_move_refused_while_a_card_runs_is_a_409_with_its_message(api):
    client, service, mac, pc, tmp_path = api
    batch, card, _, _ = make_normal_batch(service, tmp_path)
    service._passes.update(card.id, status="running")

    for path in ("move/plan", "move"):
        response = client.post(f"/api/production/batches/{batch.id}/{path}", json={"runOn": "pc", "outputRoot": str(nas_output(tmp_path))})
        assert response.status_code == 409
        assert "This batch is waiting or running. Pause or stop it first" in response.json()["detail"]
    assert mac.copies == [] and pc.copies == []


def test_a_short_destination_is_a_422_with_the_amount_needed_and_copies_nothing(api, monkeypatch):
    client, service, mac, pc, tmp_path = api
    batch, _, _, _ = make_normal_batch(service, tmp_path)
    monkeypatch.setattr(LOCAL_FILES, "free", lambda path: 10)

    response = client.post(f"/api/production/batches/{batch.id}/move", json={"runOn": "pc", "outputRoot": str(nas_output(tmp_path))})

    assert response.status_code == 422
    assert "needs 72 bytes free to take this move, but has 10" in response.json()["detail"]
    assert mac.copies == [] and pc.copies == []
    assert client.get(f"/api/production/batches/{batch.id}").json()["batch"]["mode"] == "normal"


def test_a_move_to_no_worker_is_refused_as_invalid_input(api):
    client, service, _, _, tmp_path = api
    batch, _, _, _ = make_normal_batch(service, tmp_path)

    response = client.post(f"/api/production/batches/{batch.id}/move", json={"runOn": "any", "outputRoot": str(nas_output(tmp_path))})

    assert response.status_code == 422
    assert "Choose a worker to move this batch to" in response.json()["detail"]
