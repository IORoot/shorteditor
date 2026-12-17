import io
import json
import urllib.error

import pytest
from fastapi.testclient import TestClient

from collector_server.main import create_default_app
from collector_server.shared import openrouter


def test_the_key_is_saved_but_only_its_last_four_characters_come_back(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    client = TestClient(create_default_app())
    assert client.get("/api/settings/ai").json() == {"keySet": False, "keyHint": None, "model": "nvidia/nemotron-3.5-super-vl"}
    saved = client.put("/api/settings/ai", json={"key": "sk-or-secret-1234"}).json()
    assert saved == {"keySet": True, "keyHint": "...1234", "model": "nvidia/nemotron-3.5-super-vl"}
    assert "secret" not in client.get("/api/settings/ai").text
    assert client.put("/api/settings/ai", json={"key": ""}).json() == {"keySet": False, "keyHint": None, "model": "nvidia/nemotron-3.5-super-vl"}


@pytest.mark.full
def test_the_model_is_saved_and_an_empty_one_goes_back_to_the_default(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    client = TestClient(create_default_app())
    assert client.put("/api/settings/ai", json={"model": "openai/gpt-4o"}).json()["model"] == "openai/gpt-4o"
    assert client.get("/api/settings/ai").json()["model"] == "openai/gpt-4o"
    assert client.put("/api/settings/ai", json={"model": ""}).json()["model"] == "nvidia/nemotron-3.5-super-vl"
    assert client.put("/api/settings/ai", json={"model": "two words"}).status_code == 400


@pytest.mark.full
def test_a_key_with_spaces_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    client = TestClient(create_default_app())
    assert client.put("/api/settings/ai", json={"key": "two words"}).status_code == 400



MODELS_LISTING = {"data": [{"id": "nvidia/nemotron-3.5-super-vl", "architecture": {"input_modalities": ["text", "image", "video"]}}]}


class ConnectionReply:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.body).encode("utf-8")


def fake_openrouter(monkeypatch, key_reply, models_reply):
    """Answers the two read-only OpenRouter endpoints. Each reply is a body or an exception to raise."""
    calls = []

    def opener(request, timeout):
        calls.append(request)
        reply = key_reply if request.full_url.endswith("/api/v1/key") else models_reply
        if isinstance(reply, BaseException):
            raise reply
        return ConnectionReply(reply)

    monkeypatch.setattr(openrouter.urllib.request, "urlopen", opener)
    return calls


def app_with_key(tmp_path, monkeypatch, key="sk-or-secret-1234"):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    client = TestClient(create_default_app())
    if key:
        client.put("/api/settings/ai", json={"key": key})
    return client


def test_test_connection_passes_when_the_key_and_model_are_accepted_and_reports_input_types(tmp_path, monkeypatch):
    calls = fake_openrouter(monkeypatch, {"data": {"label": "x"}}, MODELS_LISTING)
    client = app_with_key(tmp_path, monkeypatch)
    result = client.get("/api/settings/ai/test").json()
    assert result == {
        "keyAccepted": {"passed": True, "error": None},
        "modelExists": {"passed": True, "error": None},
        "inputTypes": ["text", "image", "video"],
    }
    assert sorted(request.full_url for request in calls) == ["https://openrouter.ai/api/v1/key", "https://openrouter.ai/api/v1/models"]
    assert all(request.data is None for request in calls)
    assert all(request.get_header("Authorization") == "Bearer sk-or-secret-1234" for request in calls)


def test_test_connection_shows_openrouter_error_text_for_a_rejected_key_and_an_unknown_model(tmp_path, monkeypatch):
    body = io.BytesIO(json.dumps({"error": {"message": "Invalid API key"}}).encode("utf-8"))
    fake_openrouter(monkeypatch, urllib.error.HTTPError("u", 401, "x", {}, body), {"data": []})
    client = app_with_key(tmp_path, monkeypatch)
    result = client.get("/api/settings/ai/test").json()
    assert result["keyAccepted"]["passed"] is False
    assert "did not accept the key" in result["keyAccepted"]["error"]
    assert "Invalid API key" in result["keyAccepted"]["error"]
    assert result["modelExists"] == {"passed": False, "error": "OpenRouter does not know the model nvidia/nemotron-3.5-super-vl. Check the model in Settings"}
    assert result["inputTypes"] == []


def test_test_connection_without_a_saved_key_says_so_and_sends_nothing(tmp_path, monkeypatch):
    calls = fake_openrouter(monkeypatch, {}, MODELS_LISTING)
    client = app_with_key(tmp_path, monkeypatch, key="")
    result = client.get("/api/settings/ai/test").json()
    assert result["keyAccepted"] == {"passed": False, "error": "No OpenRouter key is saved. Save one in Settings first"}
    assert result["modelExists"]["passed"] is False
    assert result["inputTypes"] == []
    assert calls == []


def test_test_connection_reports_an_unreachable_openrouter_on_both_checks(tmp_path, monkeypatch):
    fake_openrouter(monkeypatch, urllib.error.URLError("offline"), urllib.error.URLError("offline"))
    client = app_with_key(tmp_path, monkeypatch)
    result = client.get("/api/settings/ai/test").json()
    assert result["keyAccepted"] == {"passed": False, "error": "Could not reach OpenRouter. Check the connection"}
    assert result["modelExists"] == {"passed": False, "error": "Could not reach OpenRouter. Check the connection"}


def test_a_model_with_no_reported_input_types_gives_an_empty_list(tmp_path, monkeypatch):
    fake_openrouter(monkeypatch, {"data": {}}, {"data": [{"id": "nvidia/nemotron-3.5-super-vl"}]})
    client = app_with_key(tmp_path, monkeypatch)
    result = client.get("/api/settings/ai/test").json()
    assert result["modelExists"] == {"passed": True, "error": None}
    assert result["inputTypes"] == []
