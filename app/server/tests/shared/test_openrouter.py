import io
import json
import urllib.error

import pytest

from collector_server.shared import openrouter


class Reply:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode("utf-8")


def answering(monkeypatch, body):
    sent = {}

    def opener(request, timeout):
        sent["request"], sent["timeout"] = request, timeout
        return Reply(body)

    monkeypatch.setattr(openrouter.urllib.request, "urlopen", opener)
    return sent


def failing(monkeypatch, error):
    def opener(*args, **kwargs):
        raise error

    monkeypatch.setattr(openrouter.urllib.request, "urlopen", opener)


def http_error(code):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b""))


def test_send_returns_the_answer_and_why_it_stopped(monkeypatch):
    sent = answering(monkeypatch, {"choices": [{"message": {"content": "hello"}, "finish_reason": "length"}]})
    assert openrouter.send("m", [{"role": "user", "content": "hi"}], "k") == ("hello", "length")
    assert sent["timeout"] == 180
    assert sent["request"].get_header("Authorization") == "Bearer k"
    assert json.loads(sent["request"].data) == {"model": "m", "messages": [{"role": "user", "content": "hi"}]}


def test_missing_content_and_finish_reason_come_back_empty(monkeypatch):
    answering(monkeypatch, {"choices": [{"message": {"content": None}}]})
    assert openrouter.send("m", [], "k") == ("", "")


@pytest.mark.parametrize("code", [401, 403])
def test_a_refused_key_is_named(monkeypatch, code):
    failing(monkeypatch, http_error(code))
    with pytest.raises(openrouter.OpenRouterError, match="did not accept the key. Check it in Settings"):
        openrouter.send("m", [], "k")


def test_an_unknown_model_is_named(monkeypatch):
    failing(monkeypatch, http_error(404))
    with pytest.raises(openrouter.OpenRouterError, match="does not know the model m. Check the model in Settings"):
        openrouter.send("m", [], "k")


def test_a_422_is_a_refusal(monkeypatch):
    failing(monkeypatch, http_error(422))
    with pytest.raises(openrouter.OpenRouterRefused):
        openrouter.send("m", [], "k")


def test_other_http_errors_give_the_code(monkeypatch):
    failing(monkeypatch, http_error(500))
    with pytest.raises(openrouter.OpenRouterError, match="OpenRouter answered 500. Try again, or check the model in Settings"):
        openrouter.send("m", [], "k")


@pytest.mark.parametrize("error", [urllib.error.URLError("down"), TimeoutError(), OSError("reset")])
def test_a_network_error_says_it_could_not_reach_openrouter(monkeypatch, error):
    failing(monkeypatch, error)
    with pytest.raises(openrouter.OpenRouterError, match="Could not reach OpenRouter. Check the connection"):
        openrouter.send("m", [], "k")


@pytest.mark.parametrize("body", [{}, {"choices": []}, {"choices": [{"message": {}}]}, []])
def test_an_unreadable_reply_is_an_error(monkeypatch, body):
    answering(monkeypatch, body)
    with pytest.raises(openrouter.OpenRouterError, match="sent an answer the stage could not read"):
        openrouter.send("m", [], "k")


MODEL_LIST = {
    "data": [
        {"id": "z/vision", "name": "Zed Vision", "architecture": {"input_modalities": ["text", "image"]}},
        {"id": "a/text-only", "name": "Alpha Text", "architecture": {"input_modalities": ["text"]}},
        {"id": "b/vision", "name": "alpha Vision", "architecture": {"input_modalities": ["image", "text"]}},
        {"id": "c/no-architecture", "name": "Charlie"},
        {"id": "d/video", "name": "Delta", "architecture": {"input_modalities": ["video"]}},
        {"id": "e/unnamed", "architecture": {"input_modalities": ["image"]}},
    ]
}


def test_vision_models_keeps_only_models_that_take_images_sorted_by_name(monkeypatch):
    answering(monkeypatch, MODEL_LIST)
    assert [(m.id, m.name) for m in openrouter.vision_models()] == [("b/vision", "alpha Vision"), ("e/unnamed", "e/unnamed"), ("z/vision", "Zed Vision")]


def test_vision_models_sends_no_key_and_no_body_to_the_public_list(monkeypatch):
    sent = answering(monkeypatch, MODEL_LIST)
    openrouter.vision_models()
    request = sent["request"]
    assert request.full_url == "https://openrouter.ai/api/v1/models"
    assert request.data is None
    assert request.get_header("Authorization") is None
    assert sent["timeout"] == 10


@pytest.mark.parametrize("error", [urllib.error.URLError("down"), TimeoutError(), OSError("reset"), http_error(500)])
def test_vision_models_failing_to_load_is_an_error_with_a_message(monkeypatch, error):
    failing(monkeypatch, error)
    with pytest.raises(openrouter.OpenRouterError, match="Could not load"):
        openrouter.vision_models()


@pytest.mark.parametrize("body", [{}, [], {"data": "x"}, b"not json"])
def test_vision_models_an_unreadable_list_is_an_error(monkeypatch, body):
    answering(monkeypatch, body)
    with pytest.raises(openrouter.OpenRouterError, match="Could not load"):
        openrouter.vision_models()


GOOD = {"id": "g/vision", "name": "Good", "architecture": {"input_modalities": ["image"]}}


@pytest.mark.parametrize("bad", [
    {"name": "No id", "architecture": {"input_modalities": ["image"]}},
    {"id": None, "architecture": {"input_modalities": ["image"]}},
    {"id": "x/arch-list", "architecture": ["image"]},
    {"id": "x/arch-string", "architecture": "image"},
    {"id": "x/null-modalities", "architecture": {"input_modalities": None}},
    {"id": "x/modalities-number", "architecture": {"input_modalities": 5}},
    "not a dict",
    None,
    7,
])
def test_vision_models_skips_a_bad_entry_and_keeps_the_rest(monkeypatch, bad):
    answering(monkeypatch, {"data": [bad, GOOD]})
    assert [m.id for m in openrouter.vision_models()] == ["g/vision"]


# Entries trimmed from the real public list (https://openrouter.ai/api/v1/models, fetched 2026-12-10): the default tagging model takes video, another model takes images only.
REAL_ENTRIES = {
    "data": [
        {"id": "google/gemini-nano-banana-3", "name": "Google: Nano Banana 3", "architecture": {"modality": "text+image->text+image", "input_modalities": ["image", "text"], "output_modalities": ["image", "text"]}},
        {"id": "nvidia/nemotron-3.5-super-vl", "name": "NVIDIA: Nemotron 3.5 Super VL", "architecture": {"modality": "text+image+video->text", "input_modalities": ["text", "image", "video"], "output_modalities": ["text"]}},
        {"id": "~recursive/flint-latest:free", "name": "Recursive: Flint Latest (free)", "architecture": {"modality": "text->text", "input_modalities": ["text"], "output_modalities": ["text"]}},
    ]
}


def test_each_vision_model_says_whether_it_also_takes_video(monkeypatch):
    answering(monkeypatch, REAL_ENTRIES)
    assert [(m.id, m.video) for m in openrouter.vision_models()] == [("google/gemini-nano-banana-3", False), ("nvidia/nemotron-3.5-super-vl", True)]


def test_a_model_that_takes_video_but_no_images_is_still_left_out(monkeypatch):
    answering(monkeypatch, MODEL_LIST)
    assert "d/video" not in [m.id for m in openrouter.vision_models()]


def test_a_vision_model_made_without_saying_is_not_known_to_take_video():
    assert openrouter.VisionModel(id="a/b", name="A").video is False
