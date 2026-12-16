import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.settings.version import build_version_router


def client_with(monkeypatch, sha: str | None, build: str | None) -> TestClient:
    for name, value in (("SHORT_EDITOR_IMAGE_SHA", sha), ("SHORT_EDITOR_BUILD_NUMBER", build)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    app = FastAPI()
    app.include_router(build_version_router())
    return TestClient(app)


def test_a_built_image_reports_its_commit_and_build_number(monkeypatch):
    sha = "3861e84a9c1f0d2b7e6a5f4c3b2a1908f7e6d5c4"
    body = client_with(monkeypatch, sha, "42").get("/api/settings/version").json()
    assert body == {"commit": sha, "build": 42}


@pytest.mark.parametrize("sha", ["dev", "", None])
def test_a_development_build_has_no_commit(monkeypatch, sha):
    body = client_with(monkeypatch, sha, None).get("/api/settings/version").json()
    assert body == {"commit": None, "build": None}


def test_a_build_number_that_is_not_a_number_is_none(monkeypatch):
    body = client_with(monkeypatch, "abc", "not-a-number").get("/api/settings/version").json()
    assert body == {"commit": "abc", "build": None}
