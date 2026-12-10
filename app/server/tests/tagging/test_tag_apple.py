import json
import os

import pytest

from collector_server.tagging.apple_vision import AppleVisionFailed, AppleVisionUnavailable
from collector_server.tagging.file_repository import FileRepository
from collector_server.tagging.options_repository import TaggingOptionsRepository
from collector_server.tagging.tagger import TaggingError

from .support import FakeApple, FakeSend, make_client, make_ramp_video, register, requires_ffmpeg, write_png

OPTIONS = "/api/tagging/options"
TAGS = "/api/tagging/tags"
RUNS = "/api/tagging/runs"


@pytest.fixture
def image(db, tmp_path):
    write_png(tmp_path / "a.png", 1600, 800)
    return register(db, tmp_path, "a.png")


def tag(client, file_id):
    return client.post(f"/api/tagging/files/{file_id}/tag")


def use_apple(client):
    response = client.patch(OPTIONS, json={"engine": "apple"})
    assert response.status_code == 200, response.text


def apple_client(db, *answers, **kwargs):
    apple = FakeApple(*answers, **{k: kwargs.pop(k) for k in ("available", "reason", "error") if k in kwargs})
    send = kwargs.pop("send", FakeSend())
    client = make_client(db, send, apple=apple, **kwargs)
    use_apple(client)
    return client, apple, send


def store_proxy_input(db):
    """Data the options endpoint would now refuse: the proxy video input kept alongside the Apple engine."""
    TaggingOptionsRepository(db).update(video_input="proxy")


def names(items):
    return [item["name"] for item in items]


# ---- the engine option and which engines can be used -------------------------------------------------------------------------


def test_the_engine_is_the_ai_model_until_apple_is_chosen(db):
    client = make_client(db)
    assert client.get(OPTIONS).json()["engine"] == "ai"
    assert client.patch(OPTIONS, json={"engine": "apple"}).json()["engine"] == "apple"
    assert client.get(OPTIONS).json()["engine"] == "apple"
    assert client.patch(OPTIONS, json={"engine": "ai"}).json()["engine"] == "ai"
    assert client.patch(OPTIONS, json={"maxTags": 3}).json()["engine"] == "ai"  # left alone by other changes


@pytest.mark.parametrize("value", ["gpt", "", "Apple", 3, True, ["apple"], {"a": 1}, 1.5])
def test_an_engine_that_is_not_ai_or_apple_is_a_plain_400_and_changes_nothing(db, value):
    client = make_client(db)
    response = client.patch(OPTIONS, json={"engine": value, "maxTags": 9})
    assert response.status_code == 400
    assert "ai, apple" in response.json()["detail"]
    after = client.get(OPTIONS).json()
    assert (after["engine"], after["maxTags"]) == ("ai", 5)


def test_an_engine_sent_as_null_is_left_as_it_was(db):
    client = make_client(db, apple=FakeApple())
    use_apple(client)
    assert client.patch(OPTIONS, json={"engine": None}).json()["engine"] == "apple"


def test_the_engines_endpoint_says_whether_apple_vision_can_be_used(db):
    assert make_client(db, apple=FakeApple()).get("/api/tagging/engines").json() == {"apple": {"available": True, "reason": None}}
    unavailable = make_client(db, apple=FakeApple(available=False, reason="Apple Vision runs on macOS only"))
    assert unavailable.get("/api/tagging/engines").json() == {"apple": {"available": False, "reason": "Apple Vision runs on macOS only"}}


def test_choosing_apple_when_it_cannot_be_used_is_a_plain_400_with_the_reason_and_changes_nothing(db):
    client = make_client(db, apple=FakeApple(available=False, reason="Apple Vision runs on macOS only"))
    response = client.patch(OPTIONS, json={"engine": "apple", "maxTags": 9})
    assert response.status_code == 400
    assert response.json()["detail"] == "Apple Vision runs on macOS only"
    after = client.get(OPTIONS).json()
    assert (after["engine"], after["maxTags"]) == ("ai", 5)


def test_going_back_to_the_ai_model_is_allowed_when_apple_cannot_be_used(db):
    apple = FakeApple()
    client = make_client(db, apple=apple)
    use_apple(client)
    apple.is_available = False
    assert client.patch(OPTIONS, json={"engine": "ai"}).status_code == 200


# ---- an image ------------------------------------------------------------------------------------------------------------------


def test_an_image_gets_apple_tags_with_apple_confidence_and_nothing_is_sent_to_the_model(db, image):
    client, apple, send = apple_client(db, [("sports_car", 0.93), ("vehicle", 0.7), ("outdoor", 0.2)], key=None)
    response = tag(client, image)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "tagged"
    assert body["tags"] == [{"name": "apple-sports-car", "confidence": 0.93}, {"name": "apple-vehicle", "confidence": 0.7}]
    assert body["reviewTags"] == [{"name": "apple-outdoor", "confidence": 0.2}]
    assert body["waitingForReview"] is True
    assert send.calls == []  # no key, no model, no offered tags were needed


def test_the_picture_is_a_resized_jpeg_file_that_is_gone_afterwards(db, image):
    client, apple, _ = apple_client(db, [("x", 0.9)])
    client.patch(OPTIONS, json={"imageMaxEdge": 400})
    tag(client, image)
    assert len(apple.calls) == 1
    path = apple.calls[0]
    assert path.endswith(".jpg") and apple.seen_as_files == [True]
    assert not os.path.exists(path)


def test_the_apple_tags_are_imported_into_the_library_as_tags_that_are_not_offered_to_the_model(db, image):
    client, _, _ = apple_client(db, [("sports_car", 0.93), ("rock climbing", 0.8)])
    tag(client, image)
    listed = {t["name"]: t for t in client.get(TAGS).json()["tags"]}
    assert set(listed) == {"apple-sports-car", "apple-rock-climbing"}
    assert all(t["offered"] is False and t["aliases"] == [] for t in listed.values())
    assert [t["name"] for t in client.get(f"{TAGS}?search=climb").json()["tags"]] == ["apple-rock-climbing"]  # searchable like any tag


def test_importing_apple_tags_does_not_change_the_vocabulary_version(db, image):
    client, _, _ = apple_client(db, [("sports_car", 0.93)])
    client.post(TAGS, json={"name": "balance"})
    before = client.get(TAGS).json()["vocabularyVersion"]
    body = tag(client, image).json()
    assert client.get(TAGS).json()["vocabularyVersion"] == before
    assert body["stamp"]["vocabularyVersion"] == before


def test_an_existing_apple_tag_is_reused_not_made_again(db, tmp_path, image):
    client, _, _ = apple_client(db, [("sports_car", 0.93)])
    second = register(db, tmp_path, "b.png")
    write_png(tmp_path / "b.png", 10, 10)
    tag(client, image)
    tag(client, second)
    assert names(client.get(TAGS).json()["tags"]) == ["apple-sports-car"]


def test_names_follow_the_tag_form_and_labels_that_cannot_be_names_are_skipped(db, image):
    labels = [("Sports_Car", 0.9), ("  fire   truck ", 0.89), ("rock & roll", 0.88), ("x" * 80, 0.87), ("", 0.86), ("café", 0.85), ("t-shirt", 0.84), ("a--b", 0.83), ("-lead", 0.82)]
    client, _, _ = apple_client(db, labels)
    client.patch(OPTIONS, json={"maxTags": 20})
    assert names(tag(client, image).json()["tags"]) == ["apple-sports-car", "apple-fire-truck", "apple-café", "apple-t-shirt"]


def test_two_labels_that_make_the_same_name_count_once_with_the_better_confidence(db, image):
    client, _, _ = apple_client(db, [("sports_car", 0.7), ("sports car", 0.9)])
    assert tag(client, image).json()["tags"] == [{"name": "apple-sports-car", "confidence": 0.9}]


def test_labels_below_the_floor_are_ignored_and_no_tag_is_made_for_them(db, image):
    client, _, _ = apple_client(db, [("good", 0.9), ("faint", 0.049), ("edge", 0.05), ("none", 0.0)])
    body = tag(client, image).json()
    assert (names(body["tags"]), names(body["reviewTags"])) == (["apple-good"], ["apple-edge"])
    assert names(client.get(TAGS).json()["tags"]) == ["apple-edge", "apple-good"]


def test_the_threshold_decides_applied_or_review_at_or_above_applies(db, image):
    client, _, _ = apple_client(db, [("a", 0.6), ("b", 0.59)])
    body = tag(client, image).json()
    assert (names(body["tags"]), names(body["reviewTags"])) == (["apple-a"], ["apple-b"])
    client.patch(OPTIONS, json={"threshold": 0.5})
    body = tag(client, image).json()
    assert (names(body["tags"]), names(body["reviewTags"])) == (["apple-a", "apple-b"], [])


def test_at_most_max_tags_are_applied_and_at_most_max_tags_queued_best_first_and_only_those_become_tags(db, image):
    labels = [(f"label{i}", 0.95 - i * 0.03) for i in range(6)] + [(f"label{i}", 0.55 - (i - 6) * 0.03) for i in range(6, 12)]  # six at or above 0.6 and six below
    client, _, _ = apple_client(db, labels)
    client.patch(OPTIONS, json={"maxTags": 2})
    body = tag(client, image).json()
    assert names(body["tags"]) == ["apple-label0", "apple-label1"]
    assert names(body["reviewTags"]) == ["apple-label6", "apple-label7"]
    assert len(client.get(TAGS).json()["tags"]) == 4  # not one for every label Apple gave


def test_apple_tags_are_never_in_the_names_offered_to_the_model_and_the_model_cannot_pick_or_propose_them(db, image):
    client, apple, send = apple_client(db, [("sports_car", 0.93)])
    tag(client, image)
    client.post(TAGS, json={"name": "balance"})
    client.patch(OPTIONS, json={"engine": "ai"})
    send.answer = json.dumps([{"name": "balance", "confidence": 0.9}, {"name": "apple-sports-car", "confidence": 0.99}, {"name": "apple-new", "confidence": 0.8}])
    body = tag(client, image).json()
    assert "apple" not in send.prompt_text()
    assert names(body["tags"]) == ["balance"]  # the apple tags the file had are gone, and the model cannot choose one
    assert client.get("/api/tagging/review/proposals").json()["items"] == []


def test_a_file_tagged_by_the_other_engine_gets_only_that_engines_tags_and_only_that_file_changes(db, tmp_path, image):
    send = FakeSend(json.dumps([{"name": "balance", "confidence": 0.9}, {"name": "rail", "confidence": 0.3}, {"name": "new-idea", "confidence": 0.8}]))
    client, apple, _ = apple_client(db, [("sports_car", 0.93)], send=send)
    write_png(tmp_path / "other.png", 10, 10)
    other = register(db, tmp_path, "other.png")
    client.post(TAGS, json={"name": "balance"})
    client.post(TAGS, json={"name": "rail"})
    client.patch(OPTIONS, json={"engine": "ai"})
    ai_body = tag(client, image).json()
    other_body = tag(client, other).json()
    assert names(ai_body["tags"]) == ["balance"] and names(ai_body["reviewTags"]) == ["rail"]
    assert ai_body["waitingForReview"] is True
    use_apple(client)
    apple_body = tag(client, image).json()
    assert names(apple_body["tags"]) == ["apple-sports-car"] and apple_body["reviewTags"] == []
    assert apple_body["waitingForReview"] is False  # the AI's queued tag and proposal went with its tags
    files = {f["id"]: f for f in client.get("/api/tagging/files").json()["files"]}
    assert names(files[other]["tags"]) == ["balance"] and files[other]["waitingForReview"] is True  # the other file keeps its AI tags, queued tag and proposal
    client.patch(OPTIONS, json={"engine": "ai"})
    again = tag(client, image).json()
    assert names(again["tags"]) == ["balance"] and again["stamp"]["engine"] == "openrouter"


def test_the_stamp_names_the_engine_and_has_no_model_of_its_own(db, image):
    client, _, _ = apple_client(db, [("sports_car", 0.93)], model="vendor/vision")
    client.patch(OPTIONS, json={"model": "other/model", "imageMaxEdge": 512})
    stamp = tag(client, image).json()["stamp"]
    assert stamp["engine"] == "apple"
    assert stamp["model"] == "apple-vision"
    assert stamp["inputSettings"] == {"engine": "apple", "kind": "image", "maxEdge": 512}
    assert stamp["taggedAt"]


def test_an_image_that_cannot_be_read_is_a_400_and_changes_nothing(db, tmp_path):
    client, apple, _ = apple_client(db, [("x", 0.9)])
    missing = register(db, tmp_path, "gone.png")
    response = tag(client, missing)
    assert response.status_code == 400 and apple.calls == []
    assert client.get("/api/tagging/files").json()["files"][0]["status"] == "pending"


def test_apple_failing_on_one_picture_leaves_the_file_as_it_was_without_stopping_the_engine(db, image):
    client, _, _ = apple_client(db, [("x", 0.9)], error=AppleVisionFailed("Apple Vision took too long to classify that picture"))
    response = tag(client, image)
    assert response.status_code == 422
    assert response.json()["detail"] == "Apple Vision took too long to classify that picture"
    assert client.get("/api/tagging/files").json()["files"][0]["status"] == "pending"
    assert client.get(TAGS).json()["tags"] == []


def test_apple_not_being_usable_is_a_plain_400_and_changes_nothing(db, image):
    client, apple, _ = apple_client(db, [("x", 0.9)])
    apple.is_available = False
    apple.reason = "Apple Vision needs the Xcode command line tools. Install them with xcode-select --install"
    response = tag(client, image)
    assert response.status_code == 400
    assert "xcode-select --install" in response.json()["detail"]
    assert apple.calls == []


def test_a_helper_that_cannot_be_built_when_asked_is_a_plain_400_too(db, image):
    client, _, _ = apple_client(db, [("x", 0.9)], error=AppleVisionUnavailable("Apple Vision's helper program could not be built: boom"))
    response = tag(client, image)
    assert response.status_code == 400 and "could not be built" in response.json()["detail"]


def test_apple_not_being_usable_is_a_lasting_failure(db, image):
    client, apple, _ = apple_client(db, [("x", 0.9)])
    apple.is_available = False
    with pytest.raises(TaggingError) as raised:
        client.app.state.tagger.tag(image)
    assert raised.value.lasting is True and raised.value.status == 400
    apple.is_available = True
    apple.error = AppleVisionUnavailable("could not be built")
    with pytest.raises(TaggingError) as raised:
        client.app.state.tagger.tag(image)
    assert raised.value.lasting is True


def test_apple_failing_on_one_picture_is_not_a_lasting_failure(db, image):
    client, _, _ = apple_client(db, [("x", 0.9)], error=AppleVisionFailed("nope"))
    with pytest.raises(TaggingError) as raised:
        client.app.state.tagger.tag(image)
    assert raised.value.lasting is False


# ---- runs ----------------------------------------------------------------------------------------------------------------------


def test_a_run_tags_with_the_chosen_engine_and_needs_no_key(db, tmp_path):
    for i in range(3):
        write_png(tmp_path / f"p{i}.png", 8, 8)
        register(db, tmp_path, f"p{i}.png")
    client, apple, send = apple_client(db, [("sports_car", 0.93)], key=None)
    assert client.post(RUNS).status_code == 201
    manager = client.app.state.runs
    while manager.step():
        pass
    body = client.get(f"{RUNS}/current").json()
    assert (body["status"], body["done"], body["failed"]) == ("finished", 3, 0)
    assert len(apple.calls) == 3 and send.calls == []
    assert all(names(f["tags"]) == ["apple-sports-car"] and f["stamp"]["engine"] == "apple" for f in client.get("/api/tagging/files").json()["files"])


def test_a_run_pauses_when_apple_cannot_be_used(db, tmp_path):
    for i in range(8):
        write_png(tmp_path / f"p{i}.png", 8, 8)
        register(db, tmp_path, f"p{i}.png")
    client, apple, _ = apple_client(db, [("x", 0.9)])
    apple.is_available = False
    client.post(RUNS)
    manager = client.app.state.runs
    while manager.step():
        pass
    body = client.get(f"{RUNS}/current").json()
    assert (body["status"], body["failed"]) == ("paused", 5)


def test_the_run_preview_counts_no_model_requests_for_apple(db, tmp_path):
    write_png(tmp_path / "p.png", 8, 8)
    register(db, tmp_path, "p.png")
    client, _, _ = apple_client(db, [])
    preview = client.get(f"{RUNS}/preview").json()
    assert (preview["files"], preview["requests"], preview["imagesSent"]) == (1, 0, 0)


# ---- video ---------------------------------------------------------------------------------------------------------------------


@pytest.fixture
def video(db, tmp_path):
    make_ramp_video(tmp_path / "v.mp4", seconds=4)
    return register(db, tmp_path, "v.mp4", kind="video")


@requires_ffmpeg
def test_a_video_is_classified_frame_by_frame_and_a_tags_confidence_is_the_share_of_frames_showing_it(db, video):
    shows = [("balance_beam", 0.9)]
    sometimes = [("balance_beam", 0.9), ("rail", 0.5)]
    faint = [("balance_beam", 0.9), ("rail", 0.49), ("sky", 0.4)]
    client, apple, send = apple_client(db, shows, shows, sometimes, faint, shows, [])
    body = tag(client, video).json()
    assert len(apple.calls) == 6 and apple.seen_as_files == [True] * 6
    assert body["tags"] == [{"name": "apple-balance-beam", "confidence": 5 / 6}]
    assert body["reviewTags"] == [{"name": "apple-rail", "confidence": 1 / 6}]  # a frame shows a tag from a confidence of 0.5
    assert "apple-sky" not in names(client.get(TAGS).json()["tags"])
    assert send.calls == []
    assert body["stamp"]["engine"] == "apple" and body["stamp"]["inputSettings"] == {"engine": "apple", "kind": "video", "mode": "spread", "frames": 6, "maxEdge": 1024}


@requires_ffmpeg
def test_the_number_of_frames_follows_the_frame_options(db, video):
    client, apple, _ = apple_client(db, [("a", 0.9)])
    client.patch(OPTIONS, json={"videoFrameCount": 3})
    body = tag(client, video).json()
    assert len(apple.calls) == 3
    assert body["tags"] == [{"name": "apple-a", "confidence": 1.0}]
    assert body["stamp"]["inputSettings"]["frames"] == 3


@requires_ffmpeg
def test_a_single_frame_video_uses_apples_own_confidence_for_that_frame(db, video):
    client, apple, _ = apple_client(db, [("a", 0.8), ("b", 0.3), ("c", 0.01)])
    client.patch(OPTIONS, json={"videoFrameMode": "single", "videoFramePosition": 25})
    body = tag(client, video).json()
    assert len(apple.calls) == 1
    assert body["tags"] == [{"name": "apple-a", "confidence": 0.8}]
    assert body["reviewTags"] == [{"name": "apple-b", "confidence": 0.3}]
    assert body["stamp"]["inputSettings"] == {"engine": "apple", "kind": "video", "mode": "single", "position": 25.0, "maxEdge": 1024}


@requires_ffmpeg
def test_a_video_proxy_is_refused_for_apple_with_a_plain_400_and_the_file_is_left_alone(db, video, tmp_path):
    client, apple, send = apple_client(db, [("a", 0.9)])
    store_proxy_input(db)
    response = tag(client, video)
    assert response.status_code == 400
    assert response.json()["detail"] == "The Apple engine classifies frames. Choose sampled frames for video"
    assert apple.calls == [] and send.calls == []
    assert client.get("/api/tagging/files").json()["files"][0]["status"] == "pending"
    assert not os.path.exists(tmp_path / "proxies")


@requires_ffmpeg
def test_proxy_mode_does_not_stop_apple_tagging_images(db, image):
    client, _, _ = apple_client(db, [("a", 0.9)])
    store_proxy_input(db)
    assert tag(client, image).status_code == 200


def test_the_proxy_refusal_is_a_lasting_failure_so_a_run_of_videos_stops(db, tmp_path):
    client, _, _ = apple_client(db, [("a", 0.9)])
    store_proxy_input(db)
    video_id = register(db, tmp_path, "x.mp4", kind="video")
    with pytest.raises(TaggingError) as raised:
        client.app.state.tagger.tag(video_id)
    assert raised.value.lasting is True and raised.value.status == 400


def test_the_files_listing_still_reads_back_after_apple_tagging(db, image):
    client, _, _ = apple_client(db, [("sports_car", 0.93)])
    tag(client, image)
    assert FileRepository(db).listing(image).stamp.engine == "apple"


REFUSAL = "The Apple engine classifies frames. Choose sampled frames for video"


def test_the_proxy_video_input_cannot_be_chosen_while_the_engine_is_apple(db):
    client, _, _ = apple_client(db)
    response = client.patch(OPTIONS, json={"videoInput": "proxy", "maxTags": 9})
    assert response.status_code == 400 and response.json()["detail"] == REFUSAL
    after = client.get(OPTIONS).json()
    assert (after["videoInput"], after["maxTags"]) == ("frames", 5)


def test_apple_cannot_be_chosen_while_the_video_input_is_a_proxy(db):
    client = make_client(db, apple=FakeApple())
    assert client.patch(OPTIONS, json={"videoInput": "proxy"}).status_code == 200
    response = client.patch(OPTIONS, json={"engine": "apple", "maxTags": 9})
    assert response.status_code == 400 and response.json()["detail"] == REFUSAL
    after = client.get(OPTIONS).json()
    assert (after["engine"], after["videoInput"], after["maxTags"]) == ("ai", "proxy", 5)


def test_apple_and_frames_can_be_chosen_in_one_change_from_a_proxy(db):
    client = make_client(db, apple=FakeApple())
    client.patch(OPTIONS, json={"videoInput": "proxy"})
    response = client.patch(OPTIONS, json={"engine": "apple", "videoInput": "frames"})
    assert response.status_code == 200
    assert (response.json()["engine"], response.json()["videoInput"]) == ("apple", "frames")


def test_stored_apple_with_a_proxy_does_not_make_a_change_to_other_options_fail(db):
    client, _, _ = apple_client(db)
    store_proxy_input(db)
    assert client.patch(OPTIONS, json={"maxTags": 9}).status_code == 200
    assert client.patch(OPTIONS, json={"proxyQuality": "high"}).status_code == 200


def test_a_refused_apple_proxy_tag_for_a_tagged_video_leaves_its_proxy_alone(db, tmp_path):
    client, _, _ = apple_client(db, proxy_folder=tmp_path / "proxies")
    video_id = register(db, tmp_path, "x.mp4", kind="video")
    db.execute("UPDATE tagging_files SET status = 'tagged' WHERE id = ?", (video_id,))
    store_proxy_input(db)
    (tmp_path / "proxies").mkdir()
    kept = client.app.state.tagger._proxies.path_for("fp-x.mp4", "low")
    open(kept, "wb").write(b"proxy")
    with pytest.raises(TaggingError, match="classifies frames"):
        client.app.state.tagger.tag(video_id)
    assert os.path.exists(kept)
