from datetime import datetime

import pytest

from collector_server.collection.api import create_app
from collector_server.collection.models import ScheduleDraft
from collector_server.collection.scheduler import WatchInfo
from collector_server.collection.seed import seed_demo
from collector_server.collection.service import CollectorService
from fastapi.testclient import TestClient
from tests.collection.test_api_config import payload


@pytest.fixture
def service(collectors, runs, clock):
    away = WatchInfo(last_checked=datetime(2026, 11, 16, 12, 0), unreachable=True)
    service = CollectorService(collectors, runs, clock, watch_info=lambda collector_id: away, worker_exists=lambda worker_id: worker_id == "ssh-mac", worker_label=lambda worker_id: "Mac")
    seed_demo(collectors, service.save_schedule)
    return service


def auto_note(service, **config):
    client = TestClient(create_app(service))
    client.put("/api/collectors/1", json=payload(**config))
    service.save_schedule(1, ScheduleDraft(enabled=True, kind="daily", time="02:00", mode="auto"))
    return client.get("/api/collectors/1").json()["statusNote"]


def test_a_worker_source_that_cannot_be_reached_says_so_in_the_list(service):
    note = auto_note(service)
    assert note["text"].lower().startswith("worker unreachable")


def test_a_local_source_that_cannot_be_reached_keeps_its_wording(service):
    note = auto_note(service, sourceType="local", workerId="", inputFolder="/volume1/clips")
    assert note["text"].startswith("Source unreachable")
