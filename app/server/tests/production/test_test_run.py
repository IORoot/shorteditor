from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.production import ai_test_run
from collector_server.production.ai_test_run import AiTestRequest, AiTestRunner
from collector_server.production.api import build_router
from collector_server.production.proxy_cache import ProxyCache
from collector_server.production.schema import ensure_schema
from collector_server.production.stage_api import StageError
from collector_server.production.stages import detect_action as stage
from collector_server.production.stages.detect_action import first_content as real_first_content
from collector_server.shared import openrouter

KEY = "sk-test-key-that-must-not-leak"


@pytest.fixture(autouse=True)
def text_only_first_message(monkeypatch):
    monkeypatch.setattr(stage, "first_content", lambda prompt, frames, length, files=None: [{"type": "text", "text": prompt}])


@pytest.fixture
def video(tmp_path, monkeypatch):
    clip = tmp_path / "practice.mp4"
    clip.write_bytes(b"x")
    monkeypatch.setattr(ai_test_run, "video_duration", lambda path: 60.0)
    return str(clip)


class Model:
    """Stands in for the model and the frame extraction: counts the calls and answers from a list."""

    def __init__(self, monkeypatch, answers=('{"actions": [{"start": 2, "end": 5}]}',)):
        self.answers, self.asked, self.pieces = list(answers), 0, []
        monkeypatch.setattr(stage, "extract_frames", self.frames)
        monkeypatch.setattr(stage, "send", self.send)

    def frames(self, ctx, piece, folder, fps):
        self.pieces.append(piece)
        return ["f1.jpg"]

    def send(self, model, messages, key):
        self.asked += 1
        return self.answers[min(self.asked, len(self.answers)) - 1], "stop"


def request(video, **overrides):
    body = {"video": video, "model": "model-x", "prompt": "Find the action in {{SOURCE_NAME}}.", "settings": {"paddingBefore": 0, "paddingAfter": 0, "chunkSeconds": 120}}
    body.update(overrides)
    return AiTestRequest.model_validate(body)


def runner(key=KEY, proxies=None):
    return AiTestRunner(ai_key=lambda: key, proxies=proxies)


def test_the_whole_video_is_one_piece_and_the_intervals_are_in_clip_seconds(monkeypatch, video):
    model = Model(monkeypatch)
    result = runner().run(request(video))
    assert result.error is None
    assert result.duration == 60.0
    assert result.intervals == [[2.0, 5.0]]
    assert [(p.clip, p.start, p.end) for p in model.pieces] == [(video, 0.0, 60.0)]


def test_each_call_is_returned_in_the_ai_detect_log_shape(monkeypatch, video):
    Model(monkeypatch)
    result = runner().run(request(video))
    [call] = result.calls
    assert call["model"] == "model-x"
    assert call["mode"] == "frames"
    assert (call["chunk_start"], call["chunk_end"], call["attempt"]) == (0.0, 60.0, 0)
    assert call["intervals"] == [[2.0, 5.0]]
    assert call["responses"][0]["text"] == '{"actions": [{"start": 2, "end": 5}]}'
    assert call["error"] is None


def test_the_key_is_never_returned(monkeypatch, video):
    Model(monkeypatch)
    result = runner().run(request(video))
    assert KEY not in result.model_dump_json()


def test_an_unknown_variable_is_refused_before_any_call(monkeypatch, video):
    model = Model(monkeypatch)
    with pytest.raises(StageError, match="NOPE"):
        runner().run(request(video, prompt="Find {{NOPE}} in {{SOURCE_NAME}}."))
    assert model.asked == 0


def test_a_missing_key_is_reported_in_the_result_without_a_call(monkeypatch, video):
    model = Model(monkeypatch)
    result = runner(key=None).run(request(video))
    assert "OpenRouter key" in result.error
    assert result.intervals == []
    assert model.asked == 0


def test_a_failed_model_call_is_the_error_and_its_record_keeps_it(monkeypatch, video):
    def refuse(model, messages, key):
        raise StageError("the model is busy")

    monkeypatch.setattr(stage, "extract_frames", lambda ctx, piece, folder, fps: ["f1.jpg"])
    monkeypatch.setattr(stage, "send", refuse)
    result = runner().run(request(video))
    assert result.error == "the model is busy"
    assert result.intervals == []
    assert result.calls[0]["error"] == "the model is busy"


def test_no_action_found_is_an_error_with_the_calls_made(monkeypatch, video):
    Model(monkeypatch, answers=('{"actions": []}',))
    result = runner().run(request(video))
    assert result.error == "The AI found no action in these clips"
    assert len(result.calls) == 1


def test_proxy_mode_sends_the_proxy_chunk_and_keeps_the_proxy_settings(monkeypatch, video, tmp_path):
    seen = {}

    def proxy(cache, *, worker, batch_id, source, fingerprint, settings):
        seen.update(source=source, batch_id=batch_id, height=settings.height)
        return str(tmp_path / "proxy.mp4")

    def cut(proxy_path, start, length, target):
        with open(target, "wb") as file:
            file.write(b"chunk")

    monkeypatch.setattr(stage, "ai_proxy_file", proxy)
    monkeypatch.setattr(stage, "cut_chunk", cut)
    monkeypatch.setattr(openrouter, "check_connection", lambda key, model: SimpleNamespace(input_types=["video"]))
    monkeypatch.setattr(stage, "send", lambda model, messages, key: ('{"actions": [{"start": 2, "end": 5}]}', "stop"))
    result = runner(proxies=ProxyCache(str(tmp_path / "proxies"))).run(request(video, settings={"sendMode": "proxy", "proxyHeight": 480, "chunkSeconds": 120, "paddingBefore": 0, "paddingAfter": 0}))
    assert result.error is None
    assert seen == {"source": video, "batch_id": 0, "height": 480}
    assert result.calls[0]["mode"] == "proxy"
    assert result.calls[0]["proxy"]["height"] == 480


def test_the_route_answers_with_the_result_and_refuses_a_bad_variable_with_422(monkeypatch, video):
    model = Model(monkeypatch)
    app = FastAPI()
    app.include_router(build_router(object(), ai_tests=runner()))
    client = TestClient(app)
    ok = client.post("/api/production/ai-tests", json={"video": video, "model": "model-x", "prompt": "Find {{SOURCE_NAME}}.", "settings": {"chunkSeconds": 120, "paddingBefore": 0, "paddingAfter": 0}})
    assert ok.status_code == 200
    assert ok.json()["intervals"] == [[2.0, 5.0]]
    bad = client.post("/api/production/ai-tests", json={"video": video, "model": "model-x", "prompt": "Find {{NOPE}}.", "settings": {}})
    assert bad.status_code == 422
    assert "NOPE" in bad.json()["detail"]
    assert model.asked == 1


def test_a_video_that_is_not_there_is_422(monkeypatch):
    app = FastAPI()
    app.include_router(build_router(object(), ai_tests=runner()))
    response = TestClient(app).post("/api/production/ai-tests", json={"video": "/no/such/file.mp4", "model": "model-x", "prompt": "Find it.", "settings": {}})
    assert response.status_code == 422

def test_the_result_says_the_cut_points_that_were_used_which_is_always_send(monkeypatch, video):
    Model(monkeypatch)
    result = runner().run(request(video, settings={"cutPoints": "use_stored", "paddingBefore": 0, "paddingAfter": 0, "chunkSeconds": 120}))
    assert result.cut_points == "always_send"


def _rows(db):
    tables = [row["name"] for row in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")]
    return {name: [tuple(row) for row in db.query(f"SELECT * FROM {name}")] for name in tables}


def test_a_test_run_writes_nothing_to_the_database(monkeypatch, video, db):
    ensure_schema(db)
    before = _rows(db)
    Model(monkeypatch)
    result = runner().run(request(video))
    assert result.error is None and result.calls
    assert _rows(db) == before


def test_each_attempt_records_the_request_as_sent_with_the_prompt_text_and_no_key(monkeypatch, video):
    Model(monkeypatch)
    result = runner().run(request(video))
    [attempt] = result.calls[0]["responses"]
    assert attempt["request"] == [{"role": "user", "content": [{"type": "text", "text": "Find the action in practice.mp4."}]}]
    assert attempt["intervals"] == [[2.0, 5.0]]
    assert KEY not in result.model_dump_json()


def test_a_retry_records_the_whole_conversation_as_sent(monkeypatch, video):
    Model(monkeypatch, answers=('{"actions": []', '{"actions": [{"start": 2, "end": 5}]}'))
    result = runner().run(request(video))
    first, second = result.calls[0]["responses"]
    assert [message["role"] for message in second["request"]] == ["user", "assistant", "user"]
    assert second["request"][1] == {"role": "assistant", "content": '{"actions": []'}
    assert isinstance(second["request"][2]["content"], str) and second["request"][2]["content"]
    assert first["request"] == [{"role": "user", "content": [{"type": "text", "text": "Find the action in practice.mp4."}]}]


def test_a_proxy_request_describes_the_video_by_its_settings_and_bytes_not_its_data(monkeypatch, video, tmp_path):
    def cut(proxy_path, start, length, target):
        with open(target, "wb") as file:
            file.write(b"chunk")

    monkeypatch.setattr(stage, "ai_proxy_file", lambda cache, **kwargs: str(tmp_path / "proxy.mp4"))
    monkeypatch.setattr(stage, "cut_chunk", cut)
    monkeypatch.setattr(openrouter, "check_connection", lambda key, model: SimpleNamespace(input_types=["video"]))
    monkeypatch.setattr(stage, "send", lambda model, messages, key: ('{"actions": [{"start": 2, "end": 5}]}', "stop"))
    result = runner(proxies=ProxyCache(str(tmp_path / "proxies"))).run(
        request(video, settings={"sendMode": "proxy", "proxyHeight": 480, "proxyCrf": 30, "proxyFps": 2, "chunkSeconds": 120, "paddingBefore": 0, "paddingAfter": 0}))
    [attempt] = result.calls[0]["responses"]
    video_part = attempt["request"][0]["content"][1]
    assert video_part == {"type": "video", "description": "the proxy video of 0 s to 60 s, 480 p, CRF 30, 2.0 frames per second, 5 bytes"}
    assert "base64" not in result.model_dump_json() and "data:video" not in result.model_dump_json()
    assert KEY not in result.model_dump_json()


def test_a_frames_request_says_the_frame_count_and_keeps_each_frame_time_in_the_text(monkeypatch, video, tmp_path):
    frames = [str(tmp_path / f"frame-{number}.jpg") for number in (1, 2)]
    for path in frames:
        open(path, "wb").write(b"jpeg")
    monkeypatch.setattr(stage, "first_content", real_first_content)
    monkeypatch.setattr(stage, "extract_frames", lambda ctx, piece, folder, fps: frames)
    monkeypatch.setattr(stage, "send", lambda model, messages, key: ('{"actions": [{"start": 2, "end": 5}]}', "stop"))
    result = runner().run(request(video))
    [attempt] = result.calls[0]["responses"]
    content = attempt["request"][0]["content"]
    assert content[1] == {"type": "text", "text": "Frame at 0.0 s"}
    assert content[2] == {"type": "image", "description": "frame 1 of 2"}
    assert content[4] == {"type": "image", "description": "frame 2 of 2"}
    assert "base64" not in result.model_dump_json()


def test_a_failed_send_keeps_the_request_it_sent_with_its_error(monkeypatch, video):
    def refuse(model, messages, key):
        raise StageError("the model is busy")

    monkeypatch.setattr(stage, "extract_frames", lambda ctx, piece, folder, fps: ["f1.jpg"])
    monkeypatch.setattr(stage, "send", refuse)
    result = runner().run(request(video))
    [attempt] = result.calls[0]["responses"]
    assert attempt["text"] is None
    assert attempt["error"] == "the model is busy"
    assert attempt["request"][0]["content"][0]["text"] == "Find the action in practice.mp4."
