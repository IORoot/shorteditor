import json

import pytest

from collector_server.production.pieces import Piece, PiecesData
from collector_server.production.registry import StageRegistry
from collector_server.production.stage_api import StageError
from collector_server.production import ai_detect_log
from collector_server.production.stages import detect_action as stage
from tests.production.helpers import FakeStage
from tests.production.test_api import api  # noqa: F401 - the API fixture, for the read-back test
from tests.production.test_detect_action import ctx_for
from tests.production.test_runner import NOW, Env

KEY = "sk-or-SECRET-KEY-0042"
PROMPT = "PROMPT-SENTENCE-find-the-cuts-please"


@pytest.fixture(autouse=True)
def text_only_first_message(monkeypatch):
    # the tests use no real frames, so the first message is just the prompt
    monkeypatch.setattr(stage, "first_content", lambda prompt, frames, length, files=None: [{"type": "text", "text": prompt}])


def frames_call(**overrides):
    call = {"model": "vision/model-x", "mode": "frames", "chunk_start": 0.0, "chunk_end": 110.0, "overlap": 5.0, "attempt": 0,
            "frames": 12, "proxy": None, "answers": [{"text": '{"actions": [{"start": 1, "end": 2}]}', "finish": "stop"}],
            "error": None, "intervals": [[1.0, 2.0]]}
    call.update(overrides)
    return call


def entry(call):
    return json.loads(ai_detect_log.ai_detect_entry(call))


def test_a_frames_entry_holds_the_call_details_and_the_answer():
    body = entry(frames_call())
    assert body["model"] == "vision/model-x" and body["mode"] == "frames" and body["frames"] == 12 and body["proxy"] is None
    assert (body["chunk_start"], body["chunk_end"], body["overlap"], body["attempt"]) == (0.0, 110.0, 5.0, 0)
    assert body["responses"] == [{"text": '{"actions": [{"start": 1, "end": 2}]}', "finish": "stop", "sections": [{"start": 1, "end": 2}]}]
    assert body["intervals"] == [[1.0, 2.0]] and body["error"] is None


def test_a_proxy_entry_holds_the_height_crf_and_fps():
    body = entry(frames_call(mode="proxy", frames=None, proxy={"height": 480, "crf": 32, "fps": 1.0}))
    assert body["proxy"] == {"height": 480, "crf": 32, "fps": 1.0} and body["frames"] is None


def test_an_answer_that_cannot_be_read_has_no_sections_and_a_failed_call_keeps_its_error():
    body = entry(frames_call(answers=[{"text": "sorry, no", "finish": "stop"}], error="the answer could not be read", intervals=[]))
    assert body["responses"][0]["sections"] is None and body["error"] == "the answer could not be read"


def test_the_key_and_the_prompt_are_never_written(monkeypatch, tmp_path):
    monkeypatch.setattr(stage, "extract_frames", lambda ctx, piece, folder, fps: ["f1.jpg"])
    monkeypatch.setattr(stage, "send", lambda model, messages, key: ('{"actions": [{"start": 1, "end": 2}]}', "stop"))
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"x")
    ctx = ctx_for(tmp_path, cache=str(tmp_path / "cache"), key=KEY)
    settings = stage.DetectSettings(prompt=PROMPT + " {{SOURCE_NAME}}", padding_before=0, padding_after=0)
    stage.DetectAction().run(PiecesData(items=[Piece(clip=str(clip), clip_duration=60)]), settings, ctx)
    texts = [ai_detect_log.ai_detect_entry(call) for call in ctx.ai_calls]
    assert texts and all(KEY not in text and PROMPT not in text for text in texts)


class Recording(FakeStage):
    """A stage that records the model calls it is given, then fails or finishes as told."""

    def __init__(self, calls, fail=None):
        super().__init__("scan", "Scan folder", {"none": "pieces"}, "first")
        self.calls, self.fail = calls, fail

    def run(self, data, settings, ctx):
        ctx.ai_calls.extend(self.calls)
        if self.fail:
            raise StageError(self.fail)
        return data


@pytest.fixture
def runs(db, tmp_path):
    class Runs:
        def __init__(self):
            self.env = Env(db, tmp_path)

        def run(self, calls, fail=None):
            registry = StageRegistry()
            registry.register(Recording(calls, fail))
            registry.register(FakeStage("order", "Order clips", {"pieces": "pieces"}))
            registry.register(FakeStage("join", "Join in order", {"pieces": "video"}))
            registry.register(FakeStage("render", "Render", {"video": "video"}, "last"))
            self.env.runner._registry = registry
            queued = self.env.queue(keys=["scan", "order", "join", "render"])
            self.env.run(queued)
            return queued

        def entries(self, pass_id):
            return [json.loads(text) for _, text in self.env.logs.entries(pass_id, "ai_detect")]

    return Runs()


def test_each_call_is_written_once_in_order_with_its_retry_attempt(runs):
    first = frames_call(attempt=0, error="the model rejected the video")
    second = frames_call(attempt=1, proxy={"height": 480, "crf": 32, "fps": 1.0}, frames=None, chunk_end=90.0)
    queued = runs.run([first, second])
    assert [(body["attempt"], body["error"]) for body in runs.entries(queued.id)] == [(0, "the model rejected the video"), (1, None)]


def test_calls_made_before_a_stage_fails_are_still_written(runs):
    queued = runs.run([frames_call(error="OpenRouter did not answer")], fail="boom")
    assert [body["error"] for body in runs.entries(queued.id)] == ["OpenRouter did not answer"]
    assert runs.env.passes.get(queued.id).status == "failed"


def test_ai_detect_entries_are_served_by_the_logs_api(api):  # noqa: F811
    api.create()
    api.repo_logs.add_many(1, "ai_detect", [(NOW, json.dumps({"model": "m"}))])
    response = api.client.get("/api/production/passes/1/logs?kind=ai_detect")
    assert response.status_code == 200
    assert response.json()["entries"] == [{"at": NOW, "text": json.dumps({"model": "m"})}]
