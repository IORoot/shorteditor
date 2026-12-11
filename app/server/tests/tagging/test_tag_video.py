import json
import os
import subprocess
import tempfile

import pytest

from collector_server.shared.openrouter import OpenRouterRefused

from .support import FakeSend, make_client, make_ramp_video, register, requires_ffmpeg

pytestmark = requires_ffmpeg

OPTIONS = "/api/tagging/options"


def frames_answer(*frames):
    """frames: for each frame, the tag names it shows."""
    return json.dumps({"frames": [{"frame": i + 1, "tags": list(tags), "proposals": []} for i, tags in enumerate(frames)]})


def image_answer(*pairs):
    return json.dumps([{"name": name, "confidence": confidence} for name, confidence in pairs])


@pytest.fixture
def video(db, tmp_path):
    make_ramp_video(tmp_path / "v.mp4", seconds=4)
    return register(db, tmp_path, "v.mp4", kind="video")


def tag(client, file_id):
    return client.post(f"/api/tagging/files/{file_id}/tag")


def add_tags(client, *names):
    return [client.post("/api/tagging/tags", json={"name": name}).json() for name in names]


def image_parts(send):
    return [part for part in send.calls[-1][1][0]["content"] if part["type"] == "image_url"]


def test_a_video_is_tagged_from_sampled_frames_in_one_request_with_the_share_of_frames_as_confidence(db, video):
    send = FakeSend(frames_answer(["balance"], ["balance"], ["balance", "rail"], ["balance"], ["rail"], []))
    client = make_client(db, send)
    add_tags(client, "balance", "rail", "vault")
    response = tag(client, video)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "tagged"
    assert body["tags"] == [{"name": "balance", "confidence": 4 / 6}]
    assert body["reviewTags"] == [{"name": "rail", "confidence": 2 / 6}]
    assert len(send.calls) == 1
    parts = image_parts(send)
    assert len(parts) == 6 and all(p["image_url"]["url"].startswith("data:image/jpeg;base64,") for p in parts)
    assert len({p["image_url"]["url"] for p in parts}) == 6  # six different moments of the video
    assert "6 frames" in send.prompt_text()


def test_the_frame_count_option_sets_how_many_images_are_sent(db, video):
    send = FakeSend(frames_answer())
    client = make_client(db, send)
    add_tags(client, "balance")
    client.patch(OPTIONS, json={"videoFrameCount": 3})
    tag(client, video)
    assert len(image_parts(send)) == 3


def test_a_tag_repeated_in_one_frame_counts_once_and_missing_frames_still_count(db, video):
    send = FakeSend(json.dumps({"frames": [{"frame": 1, "tags": ["balance", "balance"]}, {"frame": 2, "tags": ["balance"]}]}))
    client = make_client(db, send)
    add_tags(client, "balance")
    client.patch(OPTIONS, json={"videoFrameCount": 4, "threshold": 0.5})
    assert tag(client, video).json()["tags"] == [{"name": "balance", "confidence": 0.5}]


def test_the_threshold_splits_the_shares_into_applied_and_queued_tags(db, video):
    send = FakeSend(frames_answer(["balance"], ["balance"], ["balance"], ["balance", "rail"], ["vault"], []))
    client = make_client(db, send)
    add_tags(client, "balance", "rail", "vault")
    body = tag(client, video).json()
    assert body["tags"] == [{"name": "balance", "confidence": 4 / 6}]
    assert body["reviewTags"] == [{"name": "rail", "confidence": 1 / 6}, {"name": "vault", "confidence": 1 / 6}]
    assert body["waitingForReview"] is True


def test_the_most_tags_per_file_limit_holds_for_each_group(db, video):
    send = FakeSend(frames_answer(["a", "b", "c"], ["a", "b", "c"]))
    client = make_client(db, send)
    add_tags(client, "a", "b", "c")
    client.patch(OPTIONS, json={"maxTags": 2, "videoFrameCount": 2})
    assert len(tag(client, video).json()["tags"]) == 2


def test_only_offered_names_are_sent_and_aliases_are_rewritten_on_the_way_back(db, video):
    send = FakeSend(frames_answer(["equilibrium"], ["balance", "secret-tag", "parkour"]))
    client = make_client(db, send)
    balance, hidden = add_tags(client, "balance", "secret-tag")
    client.patch(f"/api/tagging/tags/{hidden['id']}", json={"offered": False})
    client.post(f"/api/tagging/tags/{balance['id']}/aliases", json={"alias": "equilibrium"})
    client.patch(OPTIONS, json={"videoFrameCount": 2})
    body = tag(client, video).json()
    text = send.prompt_text()
    assert "- balance" in text and "secret-tag" not in text and "equilibrium" not in text
    assert body["tags"] == [{"name": "balance", "confidence": 1.0}]


def test_proposals_from_a_video_carry_the_share_of_frames_that_proposed_them(db, video):
    answer = {"frames": [
        {"frame": 1, "tags": [], "proposals": [{"name": "ledge", "suggestedPrimary": "balance"}]},
        {"frame": 2, "tags": [], "proposals": [{"name": "ledge", "suggestedPrimary": None}]},
        {"frame": 3, "tags": [], "proposals": []},
        {"frame": 4, "tags": [], "proposals": []},
    ]}
    client = make_client(db, FakeSend(json.dumps(answer)))
    add_tags(client, "balance")
    client.patch(OPTIONS, json={"videoFrameCount": 4})
    body = tag(client, video).json()
    assert body["waitingForReview"] is True
    proposals = client.get("/api/tagging/review/proposals").json()["items"]
    assert [(p["name"], p["confidence"]) for p in proposals] == [("ledge", 0.5)]
    assert proposals[0]["suggestedPrimaryName"] == "balance"


def test_a_rejected_proposal_is_not_proposed_again(db, video):
    answer = json.dumps({"frames": [{"frame": 1, "tags": [], "proposals": [{"name": "ledge"}]}]})
    client = make_client(db, FakeSend(answer))
    add_tags(client, "balance")
    client.patch(OPTIONS, json={"videoFrameCount": 2})
    tag(client, video)
    client.post("/api/tagging/review/proposals/ledge/reject")
    tag(client, video)
    assert client.get("/api/tagging/review/proposals").json()["items"] == []


def test_the_stamp_for_spread_frames(db, video):
    client = make_client(db, FakeSend(frames_answer()), model="vendor/vision")
    add_tags(client, "balance")
    client.patch(OPTIONS, json={"videoFrameCount": 8, "imageMaxEdge": 512})
    stamp = tag(client, video).json()["stamp"]
    assert stamp["inputSettings"] == {"kind": "video", "mode": "spread", "frames": 8, "maxEdge": 512}
    assert stamp["engine"] == "openrouter" and stamp["model"] == "vendor/vision"


def test_single_mode_sends_one_frame_with_the_image_prompt_and_keeps_the_models_own_score(db, video):
    send = FakeSend(image_answer(("balance", 0.9), ("rail", 0.3)))
    client = make_client(db, send)
    add_tags(client, "balance", "rail")
    client.patch(OPTIONS, json={"videoFrameMode": "single", "videoFramePosition": 25})
    body = tag(client, video).json()
    assert len(image_parts(send)) == 1 and "Choose tags for this image" in send.prompt_text()
    assert body["tags"] == [{"name": "balance", "confidence": 0.9}]
    assert body["reviewTags"] == [{"name": "rail", "confidence": 0.3}]
    assert body["stamp"]["inputSettings"] == {"kind": "video", "mode": "single", "position": 25, "maxEdge": 1024}


@pytest.mark.parametrize("position, low, high", [(0, 0, 50), (100, 200, 255)])
def test_single_mode_takes_the_frame_at_the_position(db, video, tmp_path, position, low, high):
    from .support import brightness_of

    send = FakeSend(image_answer())
    client = make_client(db, send)
    add_tags(client, "balance")
    client.patch(OPTIONS, json={"videoFrameMode": "single", "videoFramePosition": position})
    assert tag(client, video).status_code == 200
    assert low <= brightness_of(image_parts(send)[0]["image_url"]["url"], tmp_path) <= high


def test_tagging_a_video_again_replaces_its_tags_and_stamp(db, video):
    send = FakeSend(frames_answer(["balance"] * 1, ["balance"], ["balance"], ["balance"], ["balance"], ["balance"]))
    client = make_client(db, send)
    add_tags(client, "balance", "rail")
    tag(client, video)
    send.answer = frames_answer(["rail"] * 1, ["rail"], ["rail"], ["rail"], ["rail"], ["rail"])
    client.patch(OPTIONS, json={"videoFrameMode": "spread", "videoFrameCount": 6})
    body = tag(client, video).json()
    assert body["tags"] == [{"name": "rail", "confidence": 1.0}]
    assert db.query("SELECT COUNT(*) AS n FROM tagging_file_tags")[0]["n"] == 1
    assert db.query("SELECT COUNT(*) AS n FROM tagging_stamps")[0]["n"] == 1


def test_a_frame_number_that_is_a_huge_string_gives_the_normal_result_not_a_server_error(db, video):
    entries = [{"frame": "9" * 5000, "tags": ["vault"]}] + [{"frame": n, "tags": ["balance"]} for n in (1, 2, 3, 4)]
    client = make_client(db, FakeSend(json.dumps({"frames": entries})))
    add_tags(client, "balance", "vault")
    response = tag(client, video)
    assert response.status_code == 200
    assert response.json()["tags"] == [{"name": "balance", "confidence": 4 / 6}]


def test_an_unreadable_answer_leaves_the_video_pending(db, video):
    client = make_client(db, FakeSend("Sorry, I cannot help"))
    add_tags(client, "balance")
    response = tag(client, video)
    assert response.status_code == 502 and "could not be read" in response.json()["detail"]
    assert client.get("/api/tagging/files").json()["files"][0]["status"] == "pending"


def test_a_refused_video_stays_pending_and_says_it_is_a_video(db, video):
    client = make_client(db, FakeSend(error=OpenRouterRefused()))
    add_tags(client, "balance")
    response = tag(client, video)
    assert response.status_code == 422 and "left pending" in response.json()["detail"] and "video" in response.json()["detail"]
    assert client.get("/api/tagging/files").json()["files"][0]["status"] == "pending"


def test_a_video_whose_length_cannot_be_read_gives_a_plain_message_and_nothing_is_sent(db, tmp_path):
    (tmp_path / "bad.mp4").write_bytes(b"not a video at all")
    bad = register(db, tmp_path, "bad.mp4", kind="video")
    send = FakeSend(frames_answer())
    client = make_client(db, send)
    add_tags(client, "balance")
    response = tag(client, bad)
    assert response.status_code == 400 and response.json()["detail"] == "That video could not be read"
    assert send.calls == []
    assert client.get("/api/tagging/files").json()["files"][0]["status"] == "pending"


def test_a_file_with_no_picture_is_refused_plainly_and_nothing_is_sent(db, tmp_path):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono", "-t", "2", str(tmp_path / "sound.mp4")], check=True)
    sound = register(db, tmp_path, "sound.mp4", kind="video")
    send = FakeSend(frames_answer())
    client = make_client(db, send)
    add_tags(client, "balance")
    response = tag(client, sound)
    assert response.status_code == 400 and response.json()["detail"] == "That file has no picture, so there is nothing to tag"
    assert send.calls == []
    assert client.get("/api/tagging/files").json()["files"][0]["status"] == "pending"


def test_a_missing_video_file_is_unreadable(db, tmp_path):
    gone = register(db, tmp_path, "gone.mp4", kind="video")
    client = make_client(db, FakeSend(frames_answer()))
    add_tags(client, "balance")
    assert tag(client, gone).status_code == 400


def test_a_video_of_no_length_is_refused_plainly(db, tmp_path, monkeypatch):
    from collector_server.shared.ffmpeg import FfmpegRunner

    monkeypatch.setattr(FfmpegRunner, "duration", lambda self, path: 0.0)
    make_ramp_video(tmp_path / "v.mp4", seconds=2)
    zero = register(db, tmp_path, "v.mp4", kind="video")
    send = FakeSend(frames_answer())
    client = make_client(db, send)
    add_tags(client, "balance")
    response = tag(client, zero)
    assert response.status_code == 400 and "no length" in response.json()["detail"]
    assert send.calls == []


def test_a_video_that_gives_no_frame_is_refused_and_stays_pending(db, tmp_path, monkeypatch):
    from collector_server.shared.ffmpeg import FfmpegRunner

    monkeypatch.setattr(FfmpegRunner, "duration", lambda self, path: 1000.0)  # claims to be far longer than it is
    make_ramp_video(tmp_path / "v.mp4", seconds=2)
    short = register(db, tmp_path, "v.mp4", kind="video")
    send = FakeSend(frames_answer())
    client = make_client(db, send)
    add_tags(client, "balance")
    response = tag(client, short)
    assert response.status_code == 400 and "frame" in response.json()["detail"]
    assert send.calls == []


def test_no_temporary_files_are_left_after_tagging_a_video(db, video, tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    client = make_client(db, FakeSend(frames_answer()))
    add_tags(client, "balance")
    assert tag(client, video).status_code == 200
    assert os.listdir(scratch) == []


def test_images_are_still_tagged_as_before(db, tmp_path):
    from .support import write_png

    write_png(tmp_path / "a.png", 100, 100)
    image = register(db, tmp_path, "a.png")
    client = make_client(db, FakeSend(image_answer(("balance", 0.9))))
    add_tags(client, "balance")
    body = tag(client, image).json()
    assert body["tags"] == [{"name": "balance", "confidence": 0.9}]
    assert body["stamp"]["inputSettings"] == {"kind": "image", "maxEdge": 1024}
