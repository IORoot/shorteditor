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


def test_a_400_about_a_duration_parameter_is_not_a_video_limit(monkeypatch):
    failing(monkeypatch, urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(json.dumps({"error": {"message": "Invalid duration value in the request"}}).encode())))
    with pytest.raises(openrouter.OpenRouterError) as caught:
        openrouter.send("m", [], "k")
    assert not isinstance(caught.value, (openrouter.OpenRouterVideoRejected, openrouter.OpenRouterOutOfCredit))


def test_a_422_saying_the_model_cannot_afford_it_is_not_out_of_credit(monkeypatch):
    failing(monkeypatch, urllib.error.HTTPError("u", 422, "x", {}, io.BytesIO(json.dumps({"error": {"message": "This request is not one we can afford to process"}}).encode())))
    with pytest.raises(openrouter.OpenRouterRefused):
        openrouter.send("m", [], "k")


def test_a_422_that_says_nothing_about_limits_is_still_a_refusal(monkeypatch):
    failing(monkeypatch, urllib.error.HTTPError("u", 422, "x", {}, io.BytesIO(json.dumps({"error": {"message": "Content flagged"}}).encode())))
    with pytest.raises(openrouter.OpenRouterRefused):
        openrouter.send("m", [], "k")


@pytest.mark.parametrize("text", ["Insufficient credits", "You are out of credit", "Not enough credits for this request"])
def test_out_of_credit_wording_is_read(monkeypatch, text):
    failing(monkeypatch, urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(json.dumps({"error": {"message": text}}).encode())))
    with pytest.raises(openrouter.OpenRouterOutOfCredit):
        openrouter.send("m", [], "k")
