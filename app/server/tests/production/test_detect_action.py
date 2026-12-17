import pytest

from collector_server.production.pieces import Piece, PiecesData
from collector_server.production.stage_api import StageContext, StageError
from collector_server.production.stages import detect_action as stage
from collector_server.shared import openrouter
from collector_server.shared.worker import LocalWorker
from collector_server.shared.worker_files import RemoteFiles


@pytest.fixture(autouse=True)
def text_only_first_message(monkeypatch):
    # the tests use no real frames, so the first message is just the prompt
    monkeypatch.setattr(stage, "first_content", lambda prompt, frames, length, files=None: [{"type": "text", "text": prompt}])


def parse_actions(text, length):
    """The usable intervals of an answer: what the stage keeps from it."""
    return stage.check_sections(stage.read_sections(text) or [], length)[0]


def ctx_for(tmp_path, cache=None, key=None):
    return StageContext(str(tmp_path), str(tmp_path), str(tmp_path), None, lambda line: None, cache_root=cache, ai_key=key)


def test_only_real_actions_inside_the_clip_are_kept():
    text = 'Sure: {"actions": [{"start": 1, "end": 4}, {"start": -2, "end": 99}, {"start": "x"}, {"start": 6, "end": 6}]}'
    assert parse_actions(text, 10) == [(1.0, 4.0), (0.0, 10.0)]
    assert parse_actions("no json here", 10) == []


def test_padding_merging_and_short_drops_stay_inside_the_clip():
    parts = [(0.2, 1.0), (2.5, 4.0), (9.0, 9.2)]
    # padding 0.5 each side clamps to [0, 10]; the first two are close so they join; the last stays separate
    assert stage.tidy_parts(parts, 10, 0.5, 0.5, 2.0, 0.5) == [(0.0, 4.5), (8.5, 9.7)]
    assert stage.tidy_parts([(5.0, 5.1)], 10, 0, 0, 2.0, 0.5) == []
    assert stage.tidy_parts([(12, 13), (4, 4)], 10, 0, 0, 0, 0) == []


def test_a_missing_key_fails_plainly(tmp_path):
    data = PiecesData(items=[Piece(clip="/clips/a.mp4", clip_duration=20)])
    with pytest.raises(StageError, match="OpenRouter key in Settings"):
        stage.DetectAction().run(data, stage.DetectSettings(), ctx_for(tmp_path))


def test_action_parts_are_placed_inside_their_piece(monkeypatch, tmp_path):
    monkeypatch.setattr(stage, "extract_frames", lambda ctx, piece, folder, fps: ["f1.jpg", "f2.jpg"])
    monkeypatch.setattr(stage, "send", lambda model, messages, key: ('{"actions": [{"start": 2, "end": 5}]}', "stop"))
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"x")
    data = PiecesData(items=[Piece(clip=str(clip), clip_duration=60, start=10, end=30)])
    result = stage.DetectAction().run(data, stage.DetectSettings(padding_before=0, padding_after=0), ctx_for(tmp_path, cache=str(tmp_path / "cache"), key="test-key"))
    assert [(p.clip, p.start, p.end) for p in result.items] == [(str(clip), 12.0, 15.0)]


class Model:
    """A stand-in for the model that counts how often it is asked and answers from a list."""

    def __init__(self, monkeypatch, answers):
        self.answers, self.asked = list(answers), 0
        monkeypatch.setattr(stage, "extract_frames", lambda ctx, piece, folder, fps: ["f1.jpg"])
        monkeypatch.setattr(stage, "send", self.send)

    def send(self, model, messages, key):
        self.asked += 1
        return self.answers[min(self.asked, len(self.answers)) - 1], "stop"


def answer(start, end):
    return '{"actions": [{"start": %s, "end": %s}]}' % (start, end)


def one_clip(tmp_path, name="a.mp4"):
    clip = tmp_path / name
    clip.write_bytes(b"x")
    return PiecesData(items=[Piece(clip=str(clip), clip_duration=60)])


def run(tmp_path, data, **settings):
    ctx = ctx_for(tmp_path, cache=str(tmp_path / "cache"), key="test-key")
    ctx.card_id = settings.pop("card", 1)
    ctx.files = settings.pop("files", ctx.files)
    ctx.cache_scope = settings.pop("scope", "")
    ctx.ai_model = settings.pop("model", ctx.ai_model)
    result = stage.DetectAction().run(data, stage.DetectSettings(padding_before=0, padding_after=0, **settings), ctx)
    return [(p.start, p.end) for p in result.items], ctx


def test_stored_cut_points_are_used_without_asking_the_model_again(monkeypatch, tmp_path):
    model = Model(monkeypatch, [answer(2, 5)])
    data = one_clip(tmp_path)
    first, _ = run(tmp_path, data)
    again, ctx = run(tmp_path, data)
    assert again == first == [(2.0, 5.0)]
    assert model.asked == 1
    assert ctx.stage_report["clips"][0]["status"] == "stored"
    assert ctx.stage_report["clips"][0]["version"] == 1


def test_a_changed_prompt_or_model_still_uses_the_stored_cut_points(monkeypatch, tmp_path):
    model = Model(monkeypatch, [answer(2, 5)])
    data = one_clip(tmp_path)
    run(tmp_path, data)
    run(tmp_path, data, prompt="Find the goals.", model="other/model")
    assert model.asked == 1


def test_always_send_makes_a_new_version_that_is_used(monkeypatch, tmp_path):
    model = Model(monkeypatch, [answer(2, 5), answer(10, 12)])
    data = one_clip(tmp_path)
    run(tmp_path, data)
    second, ctx = run(tmp_path, data, cut_points="always_send")
    assert second == [(10.0, 12.0)] and model.asked == 2
    clip = ctx.stage_report["clips"][0]
    assert (clip["status"], clip["version"], [v["number"] for v in clip["versions"]]) == ("new", 2, [1, 2])
    third, _ = run(tmp_path, data)  # back to stored: the newest version is selected
    assert third == [(10.0, 12.0)] and model.asked == 2


def test_a_clip_that_changed_or_a_different_part_has_no_stored_cut_points(monkeypatch, tmp_path):
    model = Model(monkeypatch, [answer(2, 5)])
    data = one_clip(tmp_path)
    run(tmp_path, data)
    piece = data.items[0].model_copy(update={"start": 10})
    run(tmp_path, PiecesData(items=[piece]))
    assert model.asked == 2
    (tmp_path / "a.mp4").write_bytes(b"longer file")
    run(tmp_path, data)
    assert model.asked == 3


def test_a_worker_clips_stored_cut_points_are_kept_apart_and_reused_only_while_the_file_is_unchanged(monkeypatch, tmp_path):
    model = Model(monkeypatch, [answer(2, 5)])
    data = one_clip(tmp_path)
    disk = RemoteFiles(LocalWorker("mac"))  # the worker's disk, here the same folder
    run(tmp_path, data)  # a local entry
    run(tmp_path, data, files=disk, scope="mac")
    assert model.asked == 2  # the local entry is not the worker's
    again, ctx = run(tmp_path, data, files=disk, scope="mac")
    assert model.asked == 2 and ctx.stage_report["clips"][0]["status"] == "stored"
    run(tmp_path, data, files=disk, scope="other")
    assert model.asked == 3  # another worker with the same path is not this one
    (tmp_path / "a.mp4").write_bytes(b"longer file")
    run(tmp_path, data, files=disk, scope="mac")
    assert model.asked == 4  # the file changed


def test_padding_changes_apply_to_a_stored_version_without_asking(monkeypatch, tmp_path):
    model = Model(monkeypatch, [answer(2, 5)])
    data = one_clip(tmp_path)
    run(tmp_path, data)
    ctx = ctx_for(tmp_path, cache=str(tmp_path / "cache"), key="k")
    result = stage.DetectAction().run(data, stage.DetectSettings(padding_before=1, padding_after=1), ctx)
    assert [(p.start, p.end) for p in result.items] == [(1.0, 6.0)] and model.asked == 1


def test_the_old_reuse_setting_maps_to_the_new_choice():
    assert stage.DetectSettings(**{"reuseResults": False}).cut_points == "always_send"
    assert stage.DetectSettings(**{"reuseResults": True}).cut_points == "use_stored"
    assert stage.DetectSettings().cut_points == "use_stored"


def test_send_again_makes_a_new_version_for_the_named_clips_only(monkeypatch, tmp_path):
    model = Model(monkeypatch, [answer(2, 5), answer(10, 12), answer(20, 22)])
    data = one_clip(tmp_path)
    run(tmp_path, data)
    key = stage.clip_key(data.items[0])
    again, ctx = run(tmp_path, data, resend=[key])
    assert again == [(10.0, 12.0)] and model.asked == 2
    everything, _ = run(tmp_path, data, resend=["*"])
    assert everything == [(20.0, 22.0)] and model.asked == 3


def test_each_card_keeps_its_own_chosen_version(monkeypatch, tmp_path):
    Model(monkeypatch, [answer(2, 5), answer(10, 12)])
    data = one_clip(tmp_path)
    run(tmp_path, data, card=1)
    run(tmp_path, data, card=1, cut_points="always_send")  # card 1 now has v2 selected
    cache = str(tmp_path / "cache")
    stage.versions.select(cache, stage.clip_key(data.items[0]), card=2, number=1)
    other, _ = run(tmp_path, data, card=2)
    mine, _ = run(tmp_path, data, card=1)
    assert other == [(2.0, 5.0)] and mine == [(10.0, 12.0)]


def test_at_most_ten_versions_are_kept_and_a_chosen_one_is_never_dropped(monkeypatch, tmp_path):
    Model(monkeypatch, [answer(1, 2)])
    data = one_clip(tmp_path)
    key = stage.clip_key(data.items[0])
    run(tmp_path, data, card=7)  # card 7 chooses v1
    for _ in range(11):
        run(tmp_path, data, card=1, cut_points="always_send")
    numbers = [v["number"] for v in stage.versions.list_versions(str(tmp_path / "cache"), key)]
    assert len(numbers) == 10 and 1 in numbers and numbers[-1] == 12
    assert 2 not in numbers  # the oldest version nobody chose went first


@pytest.mark.full
def test_the_sections_answer_is_read_and_variables_are_filled():
    assert parse_actions('{"sections": [{"start": 1.0, "end": 4.0, "action": "vault attempt"}]}', 10) == [(1.0, 4.0)]
    values = {"SOURCE_NAME": "a.mov", "DURATION_SECONDS": "12.3", "MAX_CUT_CONTEXT_SECONDS": "0.25", "MAX_CLASS_CUT_SECONDS": "60"}
    assert stage.render("{{SOURCE_NAME}} {{DURATION_SECONDS}} {{MAX_CUT_CONTEXT_SECONDS}} {{MAX_CLASS_CUT_SECONDS}}", values) == "a.mov 12.3 0.25 60"


@pytest.mark.full
def test_a_prompt_naming_an_undefined_variable_fails_before_the_model_is_asked(tmp_path, monkeypatch):
    monkeypatch.setattr(stage, "send", lambda *args: pytest.fail("no clip should be sent"))
    data = PiecesData(items=[Piece(clip="/clips/a.mp4", clip_duration=20)])
    with pytest.raises(StageError, match=r"\{\{CLASS_LIMIT\}\}"):
        stage.DetectAction().run(data, stage.DetectSettings(prompt="Keep clips under {{CLASS_LIMIT}} s."), ctx_for(tmp_path, key="k"))


@pytest.mark.full
def test_a_user_variable_fills_the_prompt_sent_to_the_model(monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(stage, "extract_frames", lambda ctx, piece, folder, fps: ["f1.jpg"])
    monkeypatch.setattr(stage, "send", lambda model, messages, key: sent.append(list(messages)) or ('{"actions": [{"start": 1, "end": 2}]}', "stop"))
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"x")
    data = PiecesData(items=[Piece(clip=str(clip), clip_duration=20)])
    settings = stage.DetectSettings(prompt="Max {{CLASS_LIMIT}} s in {{SOURCE_NAME}}.", variables={"CLASS_LIMIT": "45"}, cut_points="always_send")
    with open(tmp_path / "f1.jpg", "wb") as f:
        f.write(b"x")
    stage.DetectAction().run(data, settings, ctx_for(tmp_path, key="k"))
    assert sent[0][0]["content"][0]["text"] == "Max 45 s in a.mp4."


@pytest.mark.full
def test_an_answer_with_no_sections_is_asked_again_with_the_no_sections_prompt(monkeypatch, tmp_path):
    answers = iter([('{"sections": []}', "stop"), ('{"sections": [{"start": 1, "end": 3}]}', "stop")])
    sent = []

    def fake_send(model, messages, key):
        sent.append(list(messages))
        return next(answers)

    monkeypatch.setattr(stage, "send", fake_send)
    settings = stage.DetectSettings(no_sections_retry_prompt="Look again, every action.")
    raw = stage.ask_until_usable(stage.ModelCall(ctx_for(tmp_path, key="k"), settings, "k"), {}, [{"type": "text", "text": "go"}], 10, [])
    assert raw == [(1.0, 3.0)]
    assert len(sent) == 2
    assert sent[1][-1] == {"role": "user", "content": "Look again, every action."}


def test_no_sections_every_time_stops_after_the_retry_limit_and_keeps_nothing(monkeypatch, tmp_path):
    sent = []

    def fake_send(model, messages, key):
        sent.append(list(messages))
        return ('{"sections": []}', "stop")

    monkeypatch.setattr(stage, "send", fake_send)
    raw = stage.ask_until_usable(stage.ModelCall(ctx_for(tmp_path, key="k"), stage.DetectSettings(), "k"), {}, [{"type": "text", "text": "go"}], 10, [])
    assert raw == []
    assert len(sent) == stage.MAX_ANSWER_RETRIES + 1


def test_an_unreadable_answer_is_asked_again_with_the_retry_prompt(monkeypatch, tmp_path):
    answers = iter([("I cannot say.", "stop"), ('{"sections": [{"start": 1, "end": 3}]}', "stop")])
    sent = []

    def fake_send(model, messages, key):
        sent.append(list(messages))
        return next(answers)

    monkeypatch.setattr(stage, "send", fake_send)
    settings = stage.DetectSettings(retry_prompt="Try again, JSON only.")
    raw = stage.ask_until_usable(stage.ModelCall(ctx_for(tmp_path, key="k"), settings, "k"), {}, [{"type": "text", "text": "go"}], 10, [])
    assert raw == [(1.0, 3.0)]
    assert sent[1][-1] == {"role": "user", "content": "Try again, JSON only."}


@pytest.mark.full
def test_a_cut_off_answer_gets_the_output_limit_prompt(monkeypatch, tmp_path):
    answers = iter([('{"sections": [{"start": 1', "length"), ('{"sections": [{"start": 1, "end": 2}]}', "stop")])
    sent = []
    monkeypatch.setattr(stage, "send", lambda model, messages, key: sent.append(list(messages)) or next(answers))
    settings = stage.DetectSettings(output_limit_retry_prompt="Shorter please.")
    assert stage.ask_until_usable(stage.ModelCall(ctx_for(tmp_path, key="k"), settings, "k"), {}, [{"type": "text", "text": "go"}], 10, []) == [(1.0, 2.0)]
    assert sent[1][-1]["content"] == "Shorter please."


@pytest.mark.full
def test_invalid_timestamps_are_named_in_the_invalid_timestamp_prompt(monkeypatch, tmp_path):
    answers = iter([('{"sections": [{"start": 6, "end": 2}, {"start": 1, "end": 3}]}', "stop"), ('{"sections": [{"start": 1, "end": 3}]}', "stop")])
    sent = []
    monkeypatch.setattr(stage, "send", lambda model, messages, key: sent.append(list(messages)) or next(answers))
    settings = stage.DetectSettings(invalid_timestamp_prompt="Bad: {{PROBLEMS}} within {{DURATION_SECONDS}}.")
    assert stage.ask_until_usable(stage.ModelCall(ctx_for(tmp_path, key="k"), settings, "k"), {"DURATION_SECONDS": "10.0"}, [{"type": "text", "text": "go"}], 10, []) == [(1.0, 3.0)]
    assert sent[1][-1]["content"] == "Bad: 6 to 2 ends before it starts within 10.0."


@pytest.mark.full
def test_a_variable_cannot_take_a_built_in_name():
    with pytest.raises(ValueError, match="built in"):
        stage.DetectSettings(variables={"SOURCE_NAME": "x"})


@pytest.mark.full
def test_a_clip_openrouter_refuses_is_skipped_and_not_saved(monkeypatch, tmp_path):
    def refuse(*args):
        raise stage.ClipRefused()

    monkeypatch.setattr(stage, "send", refuse)
    monkeypatch.setattr(stage, "extract_frames", lambda ctx, piece, folder, fps: ["f1.jpg"])
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"x")
    cache = tmp_path / "cache"
    logs = []
    ctx = StageContext(str(tmp_path), str(tmp_path), str(tmp_path), None, logs.append, cache_root=str(cache), ai_key="k")
    data = PiecesData(items=[Piece(clip=str(clip), clip_duration=20)])
    with pytest.raises(StageError, match="no action"):
        stage.DetectAction().run(data, stage.DetectSettings(), ctx)
    assert any("Skipped a.mp4" in line for line in logs)
    assert not cache.exists() or not any(cache.rglob("*.json"))


@pytest.mark.full
def test_http_errors_name_their_cause(monkeypatch):
    import io
    import urllib.error

    def failing(code):
        def opener(*args, **kwargs):
            raise urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b""))
        return opener

    monkeypatch.setattr(openrouter.urllib.request, "urlopen", failing(401))
    with pytest.raises(StageError, match="did not accept the key"):
        stage.send("m", [], "k")
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", failing(404))
    with pytest.raises(StageError, match="does not know the model m"):
        stage.send("m", [], "k")
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", failing(422))
    with pytest.raises(stage.ClipRefused):
        stage.send("m", [], "k")


@pytest.mark.full
def test_the_time_the_model_took_to_answer_is_logged(monkeypatch, tmp_path):
    monkeypatch.setattr(stage, "send", lambda *args: ('{"sections": []}', "stop"))
    logs = []
    ctx = StageContext(str(tmp_path), str(tmp_path), str(tmp_path), None, logs.append, cache_root=None, ai_key="k", ai_model="m/one")
    stage.ask_until_usable(stage.ModelCall(ctx, stage.DetectSettings(), "k"), {}, [{"type": "text", "text": "go"}], 10, [])
    assert any(line.startswith("Answer from m/one after 0 s") and "stopped because stop" in line for line in logs)


# ---- T3: send mode, proxy settings, chunking, fallback ----

import io  # noqa: E402
import json  # noqa: E402
import urllib.error  # noqa: E402

from collector_server.production.ai_proxy import AiProxies  # noqa: E402
from collector_server.production.proxy_cache import ProxyCache  # noqa: E402
from collector_server.shared.openrouter import Check, ConnectionCheck  # noqa: E402


def proxy_ctx(tmp_path):
    ctx = ctx_for(tmp_path, cache=str(tmp_path / "cache"), key="k")
    ctx.ai_proxies = AiProxies(ProxyCache(str(tmp_path / "proxies")), 1, LocalWorker())
    return ctx


def long_clip(tmp_path, length=200):
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"x")
    return PiecesData(items=[Piece(clip=str(clip), clip_duration=length)])


class Replies:
    """A stand-in for the model: answers in order, or raises the exception it is given in its place."""

    def __init__(self, monkeypatch, replies):
        self.replies, self.calls = list(replies), []
        monkeypatch.setattr(stage, "send", self.send)

    def send(self, model, messages, key):
        self.calls.append(list(messages))
        reply = self.replies[min(len(self.calls), len(self.replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply, "stop"


class Proxies:
    """Stands in for the proxy encode and the chunk cut: records each height encoded and each chunk cut."""

    def __init__(self, monkeypatch, tmp_path):
        self.tmp, self.heights, self.cuts = tmp_path, [], []
        monkeypatch.setattr(stage, "ai_proxy_file", self.encode)
        monkeypatch.setattr(stage, "cut_chunk", self.cut)

    def encode(self, cache, *, worker, batch_id, source, fingerprint, settings):
        self.heights.append(settings.height)
        path = self.tmp / f"proxy-{settings.height}.mp4"
        path.write_bytes(b"proxy")
        return str(path)

    def cut(self, proxy, start, length, target):
        self.cuts.append((start, length))
        with open(target, "wb") as file:
            file.write(b"chunk")


def video_connection(monkeypatch, types=("text", "image", "video")):
    monkeypatch.setattr(openrouter, "check_connection", lambda key, model: ConnectionCheck(Check(True), Check(True), list(types)))


def http_error(code, body):
    def opener(*args, **kwargs):
        raise urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(body))
    return opener


def test_send_mode_and_proxy_settings_have_their_defaults():
    s = stage.DetectSettings()
    assert (s.send_mode, s.proxy_height, s.proxy_crf, s.proxy_fps, s.chunk_seconds, s.chunk_overlap) == ("frames", 720, 32, 2.0, 110.0, 5.0)


def test_a_chunk_length_above_120_seconds_is_refused_with_a_reason():
    with pytest.raises(ValueError, match="120"):
        stage.DetectSettings(chunk_seconds=121)


def test_the_overlap_must_be_shorter_than_the_chunk():
    with pytest.raises(ValueError, match="overlap"):
        stage.DetectSettings(chunk_seconds=10, chunk_overlap=10)


def test_a_long_piece_is_sent_in_chunks_and_merged_over_the_whole_piece(monkeypatch, tmp_path):
    monkeypatch.setattr(stage, "extract_frames", lambda ctx, piece, folder, fps: ["f1.jpg"])
    replies = Replies(monkeypatch, [answer(100, 108), answer(0, 10)])
    result = stage.DetectAction().run(long_clip(tmp_path), stage.DetectSettings(padding_before=0, padding_after=0), ctx_for(tmp_path, cache=str(tmp_path / "cache"), key="k"))
    # chunk 1 is 0-110 s, chunk 2 is 105-200 s; their intervals meet at 105 and are merged into one
    assert [(p.start, p.end) for p in result.items] == [(100.0, 115.0)]
    assert len(replies.calls) == 2


def test_frames_per_second_is_not_capped_by_the_piece_length(monkeypatch, tmp_path):
    rates = []
    monkeypatch.setattr(stage, "extract_frames", lambda ctx, piece, folder, fps: rates.append(fps) or ["f1.jpg"])
    Replies(monkeypatch, [answer(1, 2), answer(1, 2)])
    stage.DetectAction().run(long_clip(tmp_path), stage.DetectSettings(frames_per_second=1.0, padding_before=0, padding_after=0), ctx_for(tmp_path, cache=str(tmp_path / "cache"), key="k"))
    assert rates == [1.0, 1.0]


def test_each_model_call_is_recorded_for_the_log_hook(monkeypatch, tmp_path):
    monkeypatch.setattr(stage, "extract_frames", lambda ctx, piece, folder, fps: ["f1.jpg"])
    Replies(monkeypatch, [answer(1, 2), answer(1, 2)])
    ctx = ctx_for(tmp_path, cache=str(tmp_path / "cache"), key="k")
    stage.DetectAction().run(long_clip(tmp_path), stage.DetectSettings(padding_before=0, padding_after=0), ctx)
    assert [(c["mode"], c["chunk_start"], c["chunk_end"], c["attempt"]) for c in ctx.ai_calls] == [("frames", 0.0, 110.0, 0), ("frames", 105.0, 200.0, 0)]
    assert ctx.ai_calls[0]["answers"][0]["text"] == answer(1, 2)


def test_proxy_mode_encodes_each_piece_once_and_sends_each_chunk_as_one_video(monkeypatch, tmp_path):
    video_connection(monkeypatch)
    proxies = Proxies(monkeypatch, tmp_path)
    replies = Replies(monkeypatch, [answer(1, 2), answer(1, 2)])
    stage.DetectAction().run(long_clip(tmp_path), stage.DetectSettings(send_mode="proxy", padding_before=0, padding_after=0), proxy_ctx(tmp_path))
    assert proxies.heights == [720]
    assert proxies.cuts == [(0.0, 110.0), (105.0, 95.0)]
    assert len(replies.calls) == 2
    for call in replies.calls:
        part = call[0]["content"][1]
        assert part["type"] == "video_url" and part["video_url"]["url"].startswith("data:video/mp4;base64,")


def test_proxy_mode_refuses_a_model_that_takes_no_video_before_any_encoding(monkeypatch, tmp_path):
    video_connection(monkeypatch, types=("text", "image"))
    proxies = Proxies(monkeypatch, tmp_path)
    replies = Replies(monkeypatch, [answer(1, 2)])
    ctx = proxy_ctx(tmp_path)
    ctx.ai_model = "some/model"
    with pytest.raises(StageError, match="some/model.*does not take video"):
        stage.DetectAction().run(long_clip(tmp_path), stage.DetectSettings(send_mode="proxy"), ctx)
    assert proxies.heights == [] and replies.calls == []


def test_proxy_mode_lets_the_model_decide_when_no_input_types_are_reported(monkeypatch, tmp_path):
    video_connection(monkeypatch, types=())
    Proxies(monkeypatch, tmp_path)
    Replies(monkeypatch, [answer(1, 2)])
    result = stage.DetectAction().run(long_clip(tmp_path, 60), stage.DetectSettings(send_mode="proxy", padding_before=0, padding_after=0), proxy_ctx(tmp_path))
    assert [(p.start, p.end) for p in result.items] == [(1.0, 2.0)]


def test_a_rejected_video_is_retried_at_the_next_lower_height_with_shorter_chunks(monkeypatch, tmp_path):
    video_connection(monkeypatch)
    proxies = Proxies(monkeypatch, tmp_path)
    replies = Replies(monkeypatch, [stage.VideoRefused("too long"), answer(1, 2), answer(1, 2)])
    stage.DetectAction().run(long_clip(tmp_path, 110), stage.DetectSettings(send_mode="proxy", padding_before=0, padding_after=0), proxy_ctx(tmp_path))
    assert proxies.heights == [720, 480]
    assert proxies.cuts == [(0.0, 110.0), (0.0, 90.0), (85.0, 25.0)]
    assert len(replies.calls) == 3


def test_a_rejected_video_fails_the_stage_after_three_retries(monkeypatch, tmp_path):
    video_connection(monkeypatch)
    proxies = Proxies(monkeypatch, tmp_path)
    Replies(monkeypatch, [stage.VideoRefused("the video is too large")])
    with pytest.raises(StageError, match="too large"):
        stage.DetectAction().run(long_clip(tmp_path, 110), stage.DetectSettings(send_mode="proxy", padding_before=0, padding_after=0), proxy_ctx(tmp_path))
    assert proxies.heights == [720, 480, 360, 240]


def test_out_of_credit_fails_the_stage_without_a_retry(monkeypatch, tmp_path):
    video_connection(monkeypatch)
    proxies = Proxies(monkeypatch, tmp_path)
    opened = []
    body = json.dumps({"error": {"message": "Insufficient credits"}}).encode()
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", lambda *a, **k: opened.append(1) or http_error(402, body)())
    with pytest.raises(StageError, match="out of credit"):
        stage.DetectAction().run(long_clip(tmp_path, 110), stage.DetectSettings(send_mode="proxy", padding_before=0, padding_after=0), proxy_ctx(tmp_path))
    assert len(opened) == 1 and proxies.heights == [720]


@pytest.mark.parametrize("code,text", [(400, "Video is too long for this model"), (413, "File too large"), (422, "Unsupported video resolution")])
def test_a_video_limit_error_is_read_from_the_error_text(monkeypatch, code, text):
    monkeypatch.setattr(openrouter.urllib.request, "urlopen", http_error(code, json.dumps({"error": {"message": text}}).encode()))
    with pytest.raises(stage.VideoRefused):
        stage.send("m", [], "k")


def test_the_default_prompt_keeps_the_original_media_sentence():
    prompt = stage.render(stage.DetectSettings().prompt, stage.clip_values(stage.DetectSettings(), "a.mp4", 20))
    assert "the supplied proxy has the same duration and playback speed as the source" in prompt
    assert "the frames are sampled" not in prompt


def test_a_custom_prompt_can_say_how_each_mode_sends_the_clip():
    frames = stage.render("{{MEDIA_NOTE}}", stage.clip_values(stage.DetectSettings(), "a.mp4", 20))
    proxy = stage.render("{{MEDIA_NOTE}}", stage.clip_values(stage.DetectSettings(send_mode="proxy"), "a.mp4", 20))
    assert frames == "the frames are sampled from the source at 1 per second"
    assert proxy == "the video is a lower-quality copy with the same duration and playback speed as the source"


def test_a_video_chunk_openrouter_refuses_is_logged_as_video(monkeypatch, tmp_path):
    video_connection(monkeypatch)
    Proxies(monkeypatch, tmp_path)
    Replies(monkeypatch, [stage.ClipRefused()])
    ctx = proxy_ctx(tmp_path)
    with pytest.raises(StageError):
        stage.DetectAction().run(long_clip(tmp_path, 60), stage.DetectSettings(send_mode="proxy", padding_before=0, padding_after=0), ctx)
    assert "video" in ctx.ai_calls[0]["error"] and "frames" not in ctx.ai_calls[0]["error"]

def test_the_schema_gives_the_variables_default_so_the_test_modal_reads_it(): 
    schema = stage.STAGE.settings_model.model_json_schema(by_alias=True)
    assert schema["properties"]["variables"]["default"] == {"MAX_MODEL_SECTION_SECONDS": "30", "MAX_CLASS_CUT_SECONDS": "60"}
