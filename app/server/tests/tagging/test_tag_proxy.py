import base64
import hashlib
import json
import os
import threading
from pathlib import Path

import pytest

from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.shared.openrouter import OpenRouterError
from collector_server.shared.worker import LocalWorker
from collector_server.tagging import tagger as tagger_module

from .support import FakeSend, make_client, make_ramp_video, register, requires_ffmpeg

OPTIONS = "/api/tagging/options"
REVIEW = "/api/tagging/review"
PROXIES = "/api/tagging/proxies"
PROXY_BYTES = b"pretend-mp4-bytes" * 10


class FakeFfmpeg(FfmpegRunner):
    """Makes a proxy without running FFmpeg: writes fixed bytes to the target, and records each request."""

    def __init__(self, content: bytes = PROXY_BYTES) -> None:
        super().__init__(LocalWorker(), lambda line: None)
        self.content, self.runs = content, []

    def run(self, args: list[str]) -> None:
        self.runs.append(args)
        Path(args[-1]).write_bytes(self.content)

    def has_video(self, path: str) -> bool:
        return True

    def duration(self, path: str) -> float:
        return 4.0


class BlockingFfmpeg(FakeFfmpeg):
    """Holds the next proxy build until released, so something else can happen while it is being made."""

    def __init__(self) -> None:
        super().__init__()
        self.building, self.go = threading.Event(), threading.Event()

    def run(self, args: list[str]) -> None:
        self.building.set()
        assert self.go.wait(5)
        super().run(args)


def answer(*pairs, proposals=()):
    return json.dumps({"tags": [{"name": n, "confidence": c} for n, c in pairs], "proposals": [{"name": n, "confidence": 0.7, "suggestedPrimary": None} for n in proposals]})


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "proxies"


@pytest.fixture
def ffmpeg():
    return FakeFfmpeg()


@pytest.fixture
def send():
    return FakeSend(answer(("balance", 0.9)))


@pytest.fixture
def client(db, send, ffmpeg, folder):
    client = make_client(db, send, proxy_folder=folder, ffmpeg=ffmpeg)
    for name in ("balance", "rail", "vault"):
        client.post("/api/tagging/tags", json={"name": name})
    client.patch(OPTIONS, json={"videoInput": "proxy"})
    return client


def new_video(db, tmp_path, name="v.mp4"):
    (tmp_path / name).write_bytes(b"original")
    return register(db, tmp_path, name, kind="video")


def tag(client, file_id, status=200):
    response = client.post(f"/api/tagging/files/{file_id}/tag")
    assert response.status_code == status, response.text
    return response.json()


def proxies(folder):
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def video_part(send):
    return [part for part in send.calls[-1][1][0]["content"] if part["type"] == "video_url"]


# --- what is sent ---


def test_the_whole_video_goes_as_one_proxy_in_one_request_with_the_proxy_prompt_and_offered_names_only(db, tmp_path, client, send, folder):
    client.post("/api/tagging/tags", json={"name": "secret", "offered": False})
    tag(client, new_video(db, tmp_path))
    assert len(send.calls) == 1
    content = send.calls[0][1][0]["content"]
    assert [part["type"] for part in content] == ["text", "video_url"]
    url = content[1]["video_url"]["url"]
    assert url.startswith("data:video/mp4;base64,")
    assert base64.b64decode(url.split(",", 1)[1]) == PROXY_BYTES
    prompt = content[0]["text"]
    assert "one low-resolution video" in prompt and "- balance" in prompt and "- rail" in prompt and "secret" not in prompt
    assert "frame" not in prompt.lower()


def test_the_confidence_is_the_models_own_score_and_proposals_are_kept(db, tmp_path, client, send):
    send.answer = answer(("balance", 0.9), ("rail", 0.3), proposals=["handstand"])
    body = tag(client, new_video(db, tmp_path))
    assert body["tags"] == [{"name": "balance", "confidence": 0.9}]
    assert body["reviewTags"] == [{"name": "rail", "confidence": 0.3}]
    assert client.get(f"{REVIEW}/proposals").json()["items"][0]["name"] == "handstand"


def test_the_stamp_records_the_proxy_settings(db, tmp_path, client):
    assert tag(client, new_video(db, tmp_path))["stamp"]["inputSettings"] == {"kind": "video", "mode": "proxy", "quality": "low", "maxHeight": 240, "fps": 4}


@pytest.mark.parametrize("quality, height, fps", [("low", 240, 4), ("medium", 360, 6), ("high", 480, 8)])
def test_the_quality_sets_the_height_and_frame_rate_made_and_the_stamp(db, tmp_path, client, ffmpeg, quality, height, fps):
    client.patch(OPTIONS, json={"proxyQuality": quality})
    body = tag(client, new_video(db, tmp_path))
    assert body["stamp"]["inputSettings"] == {"kind": "video", "mode": "proxy", "quality": quality, "maxHeight": height, "fps": fps}
    args = ffmpeg.runs[0]
    assert f"min(ih,{height})" in args[args.index("-vf") + 1] and f"fps={fps}" in args[args.index("-vf") + 1]
    assert "-an" in args and args[args.index("-movflags") + 1] == "+faststart" and args[args.index("-pix_fmt") + 1] == "yuv420p"
    assert args[args.index("-i") + 1] == f"file:{tmp_path / 'v.mp4'}"


def test_an_image_is_still_sent_as_an_image_when_proxy_input_is_chosen(db, tmp_path, client, send, ffmpeg, folder):
    from .support import write_png

    write_png(tmp_path / "p.png", 20, 20)
    tag(client, register(db, tmp_path, "p.png"))
    assert send.image_url().startswith("data:image/jpeg") and proxies(folder) == [] and not any("libx264" in run for run in ffmpeg.runs)



# --- the cache ---


def test_a_proxy_is_kept_in_the_cache_folder_named_by_hash_not_by_the_original(db, tmp_path, client, folder, send):
    send.answer = answer(("rail", 0.2))  # queued, so the proxy stays
    tag(client, new_video(db, tmp_path, "my clip é.mp4"))
    [name] = proxies(folder)
    assert name.endswith(".mp4") and "clip" not in name and len(name) == 68
    assert not [p for p in tmp_path.iterdir() if p.suffix == ".mp4" and p.name != "my clip é.mp4"]  # nothing beside the original


def test_tagging_again_reuses_the_proxy_and_another_quality_makes_another(db, tmp_path, client, ffmpeg, folder, send):
    send.answer = answer(("rail", 0.2))
    video = new_video(db, tmp_path)
    tag(client, video)
    tag(client, video)
    assert len(ffmpeg.runs) == 1
    client.patch(OPTIONS, json={"proxyQuality": "high"})
    tag(client, video)
    assert len(ffmpeg.runs) == 2 and len(proxies(folder)) == 2


def test_a_failed_request_leaves_the_file_pending_and_the_proxy_for_the_next_try(db, tmp_path, client, ffmpeg, folder, send):
    video = new_video(db, tmp_path)
    send.error = OpenRouterError("down")
    tag(client, video, status=502)
    assert len(proxies(folder)) == 1
    send.error = None
    tag(client, video)
    assert len(ffmpeg.runs) == 1


def test_a_video_that_cannot_be_read_is_refused_plainly_and_left_pending(db, tmp_path, client, ffmpeg, folder):
    ffmpeg.has_video = lambda path: False  # type: ignore[method-assign]
    response = client.post(f"/api/tagging/files/{new_video(db, tmp_path)}/tag")
    assert response.status_code == 400 and "no picture" in response.json()["detail"]
    assert proxies(folder) == []
    assert client.get("/api/tagging/files").json()["files"][0]["status"] == "pending"


# --- the size cap ---


def test_a_proxy_over_the_cap_is_refused_with_advice_to_lower_the_quality_and_removed(db, tmp_path, client, send, folder, monkeypatch):
    monkeypatch.setattr(tagger_module, "MAX_PROXY_BYTES", len(PROXY_BYTES) - 1)
    video = new_video(db, tmp_path)
    response = client.post(f"/api/tagging/files/{video}/tag")
    assert response.status_code == 400 and "proxy quality" in response.json()["detail"].lower()
    assert send.calls == [] and proxies(folder) == []
    assert client.get("/api/tagging/files").json()["files"][0]["status"] == "pending"


def test_a_size_just_over_the_cap_is_not_rounded_down_to_the_cap(db, tmp_path, folder):
    content = b"x" * int(20.4 * 1024 * 1024)
    client = make_client(db, FakeSend(answer(("balance", 0.9))), proxy_folder=folder, ffmpeg=FakeFfmpeg(content))
    client.post("/api/tagging/tags", json={"name": "balance"})
    client.patch(OPTIONS, json={"videoInput": "proxy"})
    response = client.post(f"/api/tagging/files/{new_video(db, tmp_path)}/tag")
    assert response.status_code == 400
    assert "is 20.4 MB, over the 20.0 MB that can be sent" in response.json()["detail"]


def test_the_cap_is_twenty_megabytes_of_proxy_file():
    assert tagger_module.MAX_PROXY_BYTES == 20 * 1024 * 1024


def test_a_proxy_exactly_at_the_cap_is_sent(db, tmp_path, client, send, monkeypatch):
    monkeypatch.setattr(tagger_module, "MAX_PROXY_BYTES", len(PROXY_BYTES))
    tag(client, new_video(db, tmp_path))
    assert len(send.calls) == 1


# --- when a proxy is removed ---


def test_a_proxy_is_removed_right_after_tagging_when_nothing_is_waiting(db, tmp_path, client, folder):
    tag(client, new_video(db, tmp_path))
    assert proxies(folder) == []


def test_a_proxy_stays_while_queued_tags_wait_and_goes_when_the_last_is_approved(db, tmp_path, client, send, folder):
    send.answer = answer(("balance", 0.9), ("rail", 0.2), ("vault", 0.1))
    video = new_video(db, tmp_path)
    body = tag(client, video)
    assert len(proxies(folder)) == 1 and body["waitingForReview"] is True
    tags = {t["name"]: t["id"] for t in client.get("/api/tagging/tags").json()["tags"]}
    client.post(f"{REVIEW}/{video}/{tags['rail']}/approve")
    assert len(proxies(folder)) == 1
    client.post(f"{REVIEW}/{video}/{tags['vault']}/reject")
    assert proxies(folder) == []


@pytest.mark.parametrize("action", ["approve-all", "reject-all"])
def test_a_bulk_action_removes_the_proxies_of_every_file_it_settles(db, tmp_path, client, send, folder, action):
    send.answer = answer(("rail", 0.2))
    first, second = new_video(db, tmp_path, "a.mp4"), new_video(db, tmp_path, "b.mp4")
    (tmp_path / "b.mp4").write_bytes(b"different original")
    db.execute("UPDATE tagging_files SET fingerprint = 'other-fingerprint' WHERE id = ?", (second,))
    tag(client, first)
    tag(client, second)
    assert len(proxies(folder)) == 2
    assert client.post(f"{REVIEW}/{action}").json()["changed"] == 2
    assert proxies(folder) == []


def test_a_bulk_action_for_one_file_removes_only_that_files_proxies(db, tmp_path, client, send, folder):
    send.answer = answer(("rail", 0.2))
    first, second = new_video(db, tmp_path, "a.mp4"), new_video(db, tmp_path, "b.mp4")
    db.execute("UPDATE tagging_files SET fingerprint = 'other-fingerprint' WHERE id = ?", (second,))
    tag(client, first)
    tag(client, second)
    client.post(f"{REVIEW}/reject-all?fileId={first}")
    assert len(proxies(folder)) == 1


def test_all_qualities_of_a_file_are_removed_when_it_is_settled(db, tmp_path, client, send, folder):
    send.answer = answer(("rail", 0.2))
    video = new_video(db, tmp_path)
    tag(client, video)
    client.patch(OPTIONS, json={"proxyQuality": "high"})
    tag(client, video)
    assert len(proxies(folder)) == 2
    client.post(f"{REVIEW}/reject-all")
    assert proxies(folder) == []


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_a_proxy_stays_while_a_proposal_waits_and_goes_when_it_is_decided(db, tmp_path, client, send, folder, action):
    send.answer = answer(("balance", 0.9), proposals=["handstand"])
    tag(client, new_video(db, tmp_path))
    assert len(proxies(folder)) == 1
    assert client.post(f"{REVIEW}/proposals/handstand/{action}").status_code == 200
    assert proxies(folder) == []


def test_a_proxy_waits_for_both_the_queued_tags_and_the_proposals(db, tmp_path, client, send, folder):
    send.answer = answer(("rail", 0.2), proposals=["handstand"])
    tag(client, new_video(db, tmp_path))
    client.post(f"{REVIEW}/reject-all")
    assert len(proxies(folder)) == 1
    client.post(f"{REVIEW}/proposals/handstand/reject")
    assert proxies(folder) == []


def test_a_proposal_shared_with_another_file_keeps_that_files_proxy_until_it_is_decided(db, tmp_path, client, send, folder):
    send.answer = answer(proposals=["handstand"])
    first, second = new_video(db, tmp_path, "a.mp4"), new_video(db, tmp_path, "b.mp4")
    db.execute("UPDATE tagging_files SET fingerprint = 'other-fingerprint' WHERE id = ?", (second,))
    tag(client, first)
    tag(client, second)
    assert len(proxies(folder)) == 2
    client.post(f"{REVIEW}/proposals/handstand/reject")
    assert proxies(folder) == []


def run_in_thread(target):
    result = []
    thread = threading.Thread(target=lambda: result.append(target()))
    thread.start()
    return thread, result


def test_a_retag_that_fails_after_the_last_waiting_tag_was_approved_leaves_no_proxy(db, tmp_path, send, folder):
    ffmpeg = BlockingFfmpeg()
    ffmpeg.go.set()
    client = make_client(db, send, proxy_folder=folder, ffmpeg=ffmpeg)
    for name in ("balance", "rail"):
        client.post("/api/tagging/tags", json={"name": name})
    client.patch(OPTIONS, json={"videoInput": "proxy"})
    send.answer = answer(("rail", 0.2))
    video = new_video(db, tmp_path)
    tag(client, video)  # one tag waits, so the proxy is kept
    client.delete(PROXIES)  # the proxy is gone, so the re-tag has to build it again
    ffmpeg.building.clear()
    ffmpeg.go.clear()
    send.error = OpenRouterError("down")
    retag, _ = run_in_thread(lambda: client.post(f"/api/tagging/files/{video}/tag"))
    assert ffmpeg.building.wait(5)
    rail = next(t["id"] for t in client.get("/api/tagging/tags").json()["tags"] if t["name"] == "rail")
    approve, _ = run_in_thread(lambda: client.post(f"{REVIEW}/{video}/{rail}/approve"))
    approve.join(0.3)  # without the lock, this has already looked, found no proxy and finished
    ffmpeg.go.set()
    retag.join(5)
    approve.join(5)
    assert proxies(folder) == []


def test_a_proxy_removed_while_it_is_being_read_does_not_fail_the_tag(db, tmp_path, client, send, folder, monkeypatch):
    original, fired = os.path.getsize, []

    def getsize(path):
        if str(path).endswith(".mp4") and not fired:
            fired.append(path)
            other, _ = run_in_thread(lambda: client.delete(PROXIES))  # a clear at the moment the size is looked at
            other.join(0.3)  # waits for the lock when the proxy is read under it
        return original(path)

    monkeypatch.setattr(os.path, "getsize", getsize)
    tag(client, new_video(db, tmp_path))
    assert len(send.calls) == 1 and fired


def test_a_failed_retag_of_a_settled_file_removes_its_proxy(db, tmp_path, client, send, folder):
    video = new_video(db, tmp_path)
    tag(client, video)  # tagged, nothing waiting
    send.error = OpenRouterError("down")
    tag(client, video, status=502)
    assert proxies(folder) == []


@pytest.mark.parametrize("bad", ["not json", json.dumps({"nonsense": True})])
def test_an_unreadable_answer_for_a_settled_file_removes_its_proxy(db, tmp_path, client, send, folder, bad):
    video = new_video(db, tmp_path)
    tag(client, video)
    send.answer = bad
    tag(client, video, status=502)
    assert proxies(folder) == []


def test_a_proxy_that_cannot_be_deleted_never_fails_the_review_action(db, tmp_path, client, send, folder, monkeypatch):
    send.answer = answer(("rail", 0.2))
    video = new_video(db, tmp_path)
    tag(client, video)
    rail = client.get("/api/tagging/tags").json()["tags"]
    rail_id = next(t["id"] for t in rail if t["name"] == "rail")

    def refuse(path):
        raise PermissionError(path)

    monkeypatch.setattr(os, "unlink", refuse)
    response = client.post(f"{REVIEW}/{video}/{rail_id}/approve")
    assert response.status_code == 200 and response.json() == {"total": 0}
    assert client.get("/api/tagging/files").json()["files"][0]["tags"][0]["name"] == "rail"


def test_a_proxy_that_cannot_be_deleted_never_fails_a_proposal_action_or_tagging(db, tmp_path, client, send, folder, monkeypatch):
    monkeypatch.setattr(os, "unlink", lambda path: (_ for _ in ()).throw(PermissionError(path)))
    send.answer = answer(proposals=["handstand"])
    tag(client, new_video(db, tmp_path))  # tagging itself tries to remove it
    assert client.post(f"{REVIEW}/proposals/handstand/reject").status_code == 200


def test_the_proxies_endpoints_see_what_tagging_leaves_and_clear_it(db, tmp_path, client, send):
    send.answer = answer(("rail", 0.2))
    tag(client, new_video(db, tmp_path))
    body = client.get(PROXIES).json()
    assert body["count"] == 1 and body["bytes"] == len(PROXY_BYTES)
    assert client.delete(PROXIES).json() == {"removed": 1, "bytes": len(PROXY_BYTES)}
    assert client.get(PROXIES).json() == {"count": 0, "bytes": 0}


# --- with the real FFmpeg ---


@requires_ffmpeg
def test_frames_input_is_the_default_and_sends_frames_and_makes_no_proxy(db, tmp_path, folder):
    send = FakeSend(json.dumps({"frames": [{"frame": 1, "tags": ["balance"]}]}))
    client = make_client(db, send, proxy_folder=folder)
    client.post("/api/tagging/tags", json={"name": "balance"})
    make_ramp_video(tmp_path / "v.mp4", seconds=2)
    tag(client, register(db, tmp_path, "v.mp4", kind="video"))
    assert [p["type"] for p in send.calls[0][1][0]["content"]].count("image_url") == 6 and proxies(folder) == []


@requires_ffmpeg
def test_tagging_with_frames_removes_a_proxy_left_from_before_when_nothing_waits_any_more(db, tmp_path, folder):
    send = FakeSend(answer(("balance", 0.4)))
    client = make_client(db, send, proxy_folder=folder)
    client.post("/api/tagging/tags", json={"name": "balance"})
    client.patch(OPTIONS, json={"videoInput": "proxy"})
    make_ramp_video(tmp_path / "v.mp4", seconds=2)
    video = register(db, tmp_path, "v.mp4", kind="video")
    tag(client, video)
    assert len(proxies(folder)) == 1
    client.patch(OPTIONS, json={"videoInput": "frames"})
    send.answer = json.dumps({"frames": [{"frame": i, "tags": ["balance"]} for i in range(1, 7)]})
    assert tag(client, video)["waitingForReview"] is False
    assert proxies(folder) == []


@requires_ffmpeg
def test_a_real_video_is_proxied_sent_and_its_original_is_never_changed(db, tmp_path, send, folder):
    originals = tmp_path / "originals"
    originals.mkdir()
    video = make_ramp_video(originals / "clip.mp4", seconds=4, size="640x480")
    before = (hashlib.sha256(video.read_bytes()).hexdigest(), video.stat().st_mtime_ns, video.stat().st_size, sorted(p.name for p in originals.iterdir()))
    client = make_client(db, send, proxy_folder=folder)
    client.post("/api/tagging/tags", json={"name": "balance"})
    client.patch(OPTIONS, json={"videoInput": "proxy"})
    send.answer = answer(("balance", 0.4))  # queued, so the proxy stays to be looked at
    body = tag(client, register(db, originals, "clip.mp4", kind="video"))
    after = (hashlib.sha256(video.read_bytes()).hexdigest(), video.stat().st_mtime_ns, video.stat().st_size, sorted(p.name for p in originals.iterdir()))
    assert after == before
    [name] = proxies(folder)
    sent = base64.b64decode(send.video_url().split(",", 1)[1])
    assert sent == (folder / name).read_bytes() and sent[4:8] == b"ftyp" and len(sent) < video.stat().st_size
    client.delete(PROXIES)
    assert proxies(folder) == [] and video.exists()
    assert body["stamp"]["inputSettings"]["mode"] == "proxy"
