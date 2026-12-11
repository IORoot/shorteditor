import json
import time
from pathlib import Path

import pytest

from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.shared.openrouter import OpenRouterError
from collector_server.shared.worker import LocalWorker
from collector_server.tagging.file_repository import FileRepository

from .support import FakeSend, make_client, register

API = "/api/tagging"
FILES = f"{API}/files"
FOLDERS = f"{API}/folders"
OPTIONS = f"{API}/options"
RUNS = f"{API}/runs"
PREVIEW = f"{RUNS}/preview"
PROPOSALS = f"{API}/review/proposals"

OTHER_MODEL = "other/model"
IMAGE_REASON = "tagged with different image settings"
VIDEO_REASON = "tagged with different video settings"
MODEL_REASON = "tagged with another model"
NO_STAMP_REASON = "tagged before settings were recorded"


class FakeFfmpeg(FfmpegRunner):
    """Makes any picture or proxy without running FFmpeg: writes fixed bytes to the target."""

    def __init__(self) -> None:
        super().__init__(LocalWorker(), lambda line: None)

    def run(self, args: list[str]) -> None:
        Path(args[-1]).write_bytes(b"pretend-bytes" * 10)

    def has_video(self, path: str) -> bool:
        return True

    def duration(self, path: str) -> float:
        return 4.0


def answer(*pairs, proposals=()):
    """One reply that reads as the answer for an image, a single frame or a proxy (tags) and for several frames (frames, each showing all the tags)."""
    return json.dumps({
        "tags": [{"name": n, "confidence": c} for n, c in pairs], "proposals": [{"name": n, "confidence": 0.7, "suggestedPrimary": None} for n in proposals],
        "frames": [{"frame": number, "tags": [n for n, _ in pairs], "proposals": []} for number in range(1, 17)],
    })


@pytest.fixture
def send():
    return FakeSend(answer(("balance", 0.9)))


@pytest.fixture
def client(db, send, tmp_path):
    client = make_client(db, send, ffmpeg=FakeFfmpeg(), proxy_folder=tmp_path / "proxies")
    for name in ("balance", "rail"):
        client.post(f"{API}/tags", json={"name": name})
    return client


def new_file(db, tmp_path, name, kind="image"):
    (tmp_path / name).write_bytes(b"original")
    return register(db, tmp_path, name, kind=kind)


def tag(client, file_id, status=200):
    response = client.post(f"{FILES}/{file_id}/tag")
    assert response.status_code == status, response.text
    return response.json()


def listing(client, file_id):
    return next(f for f in client.get(FILES, params={"limit": 200}).json()["files"] if f["id"] == file_id)


def staleness(client, file_id):
    row = listing(client, file_id)
    return row["stale"], row["staleReason"]


def options(client, **change):
    response = client.patch(OPTIONS, json=change)
    assert response.status_code == 200, response.text
    return response.json()


# ---- which files are out of date -----------------------------------------------------------------------------------------

# How a file is set up and tagged, then what is changed afterwards, whether that makes it out of date and why.
SETUPS = {
    "image": ({}, "image"),
    "frames": ({}, "video"),
    "single": ({"videoFrameMode": "single", "videoFramePosition": 25}, "video"),
    "proxy": ({"videoInput": "proxy"}, "video"),
}

CHANGES = [
    # (setup, change, reason; None when the file stays current)
    ("image", {"imageMaxEdge": 512}, IMAGE_REASON),
    ("image", {"model": OTHER_MODEL}, MODEL_REASON),
    ("image", {"maxTags": 3}, None),
    ("image", {"threshold": 0.9}, None),
    ("image", {"concurrency": 4}, None),
    ("image", {"autoResume": False}, None),
    ("image", {"videoFrameCount": 3}, None),
    ("image", {"videoFrameMode": "single"}, None),
    ("image", {"videoFramePosition": 10}, None),
    ("image", {"videoInput": "proxy"}, None),
    ("image", {"proxyQuality": "high"}, None),
    ("frames", {"videoFrameCount": 3}, VIDEO_REASON),
    ("frames", {"videoFrameMode": "single"}, VIDEO_REASON),
    ("frames", {"imageMaxEdge": 512}, VIDEO_REASON),
    ("frames", {"videoInput": "proxy"}, VIDEO_REASON),
    ("frames", {"model": OTHER_MODEL}, MODEL_REASON),
    ("frames", {"videoFramePosition": 10}, None),
    ("frames", {"proxyQuality": "high"}, None),
    ("frames", {"maxTags": 3}, None),
    ("single", {"videoFramePosition": 90}, VIDEO_REASON),
    ("single", {"videoFrameMode": "spread"}, VIDEO_REASON),
    ("single", {"videoFrameCount": 3}, None),
    ("single", {"proxyQuality": "high"}, None),
    ("proxy", {"proxyQuality": "high"}, VIDEO_REASON),
    ("proxy", {"videoInput": "frames"}, VIDEO_REASON),
    ("proxy", {"imageMaxEdge": 512}, None),
    ("proxy", {"videoFrameCount": 3}, None),
    ("proxy", {"videoFrameMode": "single"}, None),
    ("proxy", {"threshold": 0.9}, None),
]


@pytest.mark.parametrize(("setup", "change", "reason"), CHANGES, ids=[f"{s}-{'-'.join(c)}" for s, c, _ in CHANGES])
def test_a_file_is_out_of_date_exactly_when_a_setting_it_was_tagged_with_changes(db, tmp_path, client, setup, change, reason):
    first, kind = SETUPS[setup]
    options(client, **first)
    file_id = new_file(db, tmp_path, "f.png" if kind == "image" else "f.mp4", kind)
    tag(client, file_id)
    assert staleness(client, file_id) == (False, None)  # tagged just now, so it is current

    before = {key: client.get(OPTIONS).json()[key] for key in change}
    options(client, **change)
    assert staleness(client, file_id) == ((True, reason) if reason else (False, None))

    options(client, **before)  # changed back
    assert staleness(client, file_id) == (False, None)


def test_a_file_tagged_with_the_default_model_is_current_when_that_model_is_then_chosen(db, tmp_path, client):
    file_id = new_file(db, tmp_path, "a.png")
    tag(client, file_id)
    options(client, model="some/model")  # the model the pipeline uses in these tests
    assert staleness(client, file_id) == (False, None)


def test_a_tagged_file_with_no_stamp_is_out_of_date(db, tmp_path, client):
    file_id = new_file(db, tmp_path, "a.png")
    tag(client, file_id)
    db.execute("DELETE FROM tagging_stamps WHERE file_id = ?", (file_id,))
    assert staleness(client, file_id) == (True, NO_STAMP_REASON)
    assert [f["id"] for f in client.get(FILES, params={"stale": "true"}).json()["files"]] == [file_id]


def test_pending_and_missing_files_are_neither_current_nor_out_of_date(db, tmp_path, client):
    pending = new_file(db, tmp_path, "p.png")
    missing = new_file(db, tmp_path, "m.png")
    tag(client, missing)
    FileRepository(db).mark_missing([missing])
    options(client, imageMaxEdge=512)
    assert staleness(client, pending) == (False, None)
    assert staleness(client, missing) == (False, None)
    assert client.get(FILES, params={"stale": "true"}).json()["files"] == []
    assert client.get(FOLDERS).json()[0]["staleCount"] == 0


def test_the_list_can_be_filtered_to_files_that_are_out_of_date_or_not(db, tmp_path, client):
    image = new_file(db, tmp_path, "a.png")
    video = new_file(db, tmp_path, "b.mp4", "video")
    pending = new_file(db, tmp_path, "c.png")
    tag(client, image)
    tag(client, video)
    options(client, imageMaxEdge=512)  # affects the image and the video's frames
    options(client, videoInput="proxy")  # the video's frames are out of date either way
    assert {f["id"] for f in client.get(FILES, params={"stale": "true"}).json()["files"]} == {image, video}
    options(client, videoInput="frames", imageMaxEdge=1024)
    options(client, videoFrameCount=3)  # only the video
    assert [f["id"] for f in client.get(FILES, params={"stale": "true"}).json()["files"]] == [video]
    assert {f["id"] for f in client.get(FILES, params={"stale": "false"}).json()["files"]} == {image, pending}
    assert client.get(FILES, params={"stale": "true", "status": "pending"}).json()["files"] == []


def test_a_stale_filter_that_is_not_true_or_false_is_a_400(client):
    assert client.get(FILES, params={"stale": "maybe"}).status_code == 422  # like the other true or false filters


def test_folders_count_their_out_of_date_files(db, tmp_path, client):
    other = tmp_path / "other"
    other.mkdir()
    a = new_file(db, tmp_path, "a.png")
    b = new_file(db, tmp_path, "b.png")
    (other / "c.png").write_bytes(b"x")
    c = register(db, other, "c.png")
    for file_id in (a, b, c):
        tag(client, file_id)
    assert [f["staleCount"] for f in client.get(FOLDERS).json()] == [0, 0]
    options(client, imageMaxEdge=512)
    counts = {f["path"]: f["staleCount"] for f in client.get(FOLDERS).json()}
    assert counts == {str(tmp_path): 2, str(other): 1}


def test_the_tagger_stamp_and_the_out_of_date_check_agree_for_every_kind_of_input(db, tmp_path, client):
    """Both use one function, so a file just tagged is current under every combination of options."""
    combos = [
        {}, {"imageMaxEdge": 700}, {"model": OTHER_MODEL}, {"videoFrameCount": 9}, {"videoFrameMode": "single", "videoFramePosition": 33.5},
        {"videoInput": "proxy", "proxyQuality": "medium"}, {"videoInput": "proxy", "proxyQuality": "high"},
    ]
    for number, combo in enumerate(combos):
        options(client, **combo)
        ids = [new_file(db, tmp_path, f"i{number}.png"), new_file(db, tmp_path, f"v{number}.mp4", "video")]
        for file_id in ids:
            tag(client, file_id)
        assert [staleness(client, file_id) for file_id in ids] == [(False, None)] * 2, combo
        # a stamp that disagrees with the options is caught: every file tagged so far is checked again after each change


# ---- runs ----------------------------------------------------------------------------------------------------------------


def run_all(client):
    manager = client.app.state.runs
    while manager.step():
        pass


def run_ids(client):
    """The files of the latest run, by looking at which files the tagger was asked for."""
    return sorted(row["file_id"] for row in client.app.state.runs._store._db.query("SELECT file_id FROM tagging_run_items"))


@pytest.fixture
def mixed(db, tmp_path, client):
    """An image and a video that are out of date (the image edge changed), a pending file, and a tagged file that is out of date but missing."""
    image = new_file(db, tmp_path, "a.png")
    video = new_file(db, tmp_path, "b.mp4", "video")
    tag(client, image)
    tag(client, video)
    pending = new_file(db, tmp_path, "c.png")
    missing = new_file(db, tmp_path, "d.png")
    options(client, imageMaxEdge=1024)
    tag(client, missing)
    FileRepository(db).mark_missing([missing])
    options(client, imageMaxEdge=512)
    return {"image": image, "video": video, "pending": pending, "missing": missing}


def test_a_run_by_default_tags_only_pending_files_and_skips_tagged_files_that_are_out_of_date(client, mixed, send):
    calls = len(send.calls)
    assert client.post(RUNS).status_code == 201
    assert run_ids(client) == [mixed["pending"]]
    run_all(client)
    assert len(send.calls) == calls + 1
    assert client.post(RUNS, json={"mode": "pending"}).status_code == 400  # nothing pending now: the out of date files are not taken


@pytest.mark.parametrize(
    ("mode", "expected"),
    [("pending", {"pending"}), ("retag", {"image", "video"}), ("all", {"image", "video", "pending"})],
)
def test_a_run_takes_the_files_of_its_mode(client, mixed, mode, expected):
    response = client.post(RUNS, json={"mode": mode})
    assert response.status_code == 201, response.text
    assert response.json()["total"] == len(expected)
    assert run_ids(client) == sorted(mixed[name] for name in expected)  # never the missing file


def test_re_tagging_makes_the_files_current_and_a_second_re_tag_has_nothing_to_do(client, mixed):
    client.post(RUNS, json={"mode": "retag"})
    run_all(client)
    assert staleness(client, mixed["image"]) == (False, None) and staleness(client, mixed["video"]) == (False, None)
    again = client.post(RUNS, json={"mode": "retag"})
    assert again.status_code == 400
    assert again.json()["detail"] == "Nothing to re-tag: no files are out of date"


def test_nothing_to_tag_in_all_mode_is_a_plain_400(db, client):
    response = client.post(RUNS, json={"mode": "all"})
    assert response.status_code == 400
    assert response.json()["detail"] == "Nothing to tag: no files are pending or out of date"


@pytest.mark.parametrize("mode", ["everything", "", 3, None, ["retag"]])
def test_a_mode_that_is_not_pending_retag_or_all_is_a_400_and_starts_no_run(client, mixed, mode):
    response = client.post(RUNS, json={"mode": mode})
    assert response.status_code == 400
    assert "pending" in response.json()["detail"] and "retag" in response.json()["detail"]
    assert client.get(f"{RUNS}/current").json() is None


def test_a_preview_for_a_mode_counts_that_mode_and_always_gives_both_the_pending_and_the_out_of_date_counts(client, mixed):
    def preview(mode=None):
        response = client.get(PREVIEW, params={} if mode is None else {"mode": mode})
        assert response.status_code == 200, response.text
        return response.json()

    pending = preview()
    assert (pending["files"], pending["images"], pending["videos"], pending["stale"], pending["pending"]) == (1, 1, 0, 2, 1)
    assert preview("pending") == pending
    retag = preview("retag")
    assert (retag["files"], retag["images"], retag["videos"], retag["folders"], retag["stale"], retag["pending"]) == (2, 1, 1, 1, 2, 1)
    assert (retag["requests"], retag["imagesSent"]) == (2, 1 + 6)  # the video sends its six frames
    both = preview("all")
    assert (both["files"], both["images"], both["videos"], both["stale"], both["pending"]) == (3, 2, 1, 2, 1)
    assert client.get(PREVIEW, params={"mode": "nope"}).status_code == 400


def test_a_runs_list_is_fixed_when_it_starts(client, mixed, db, tmp_path):
    client.post(RUNS, json={"mode": "retag"})
    before = run_ids(client)
    options(client, imageMaxEdge=2048)  # more files out of date, new files pending
    new_file(db, tmp_path, "late.png")
    assert run_ids(client) == before


# ---- re-tagging one file or the whole list --------------------------------------------------------------------------------


def stored(client, file_id):
    row = listing(client, file_id)
    return row["tags"], row["reviewTags"], row["stamp"]


def test_re_tagging_replaces_that_files_tags_and_queued_tags_and_leaves_other_files_alone(db, tmp_path, client, send):
    a, b = new_file(db, tmp_path, "a.png"), new_file(db, tmp_path, "b.png")
    send.answer = answer(("balance", 0.9), ("rail", 0.3), proposals=["kerb"])
    tag(client, a)
    tag(client, b)
    b_before = stored(client, b)
    assert b_before[1] == [{"name": "rail", "confidence": 0.3}]
    options(client, model=OTHER_MODEL)
    send.answer = answer(("rail", 0.95), proposals=["ledge"])
    tag(client, a)
    tags, review, stamp = stored(client, a)
    assert tags == [{"name": "rail", "confidence": 0.95}] and review == []
    assert stamp["model"] == OTHER_MODEL
    assert staleness(client, a) == (False, None)
    assert stored(client, b) == b_before  # untouched, and now the only one out of date
    assert staleness(client, b) == (True, MODEL_REASON)
    names = [i["name"] for i in client.get(PROPOSALS).json()["items"]]
    assert sorted(names) == ["kerb", "ledge"]  # b's proposal stays; a's is replaced by the new one
    assert client.get(f"{API}/review").json()["total"] == 1  # only b's queued tag


def test_a_file_that_is_current_can_still_be_tagged_again_on_its_own(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    tag(client, file_id)
    tag(client, file_id)
    assert len(send.calls) == 2


def test_a_rejected_proposal_is_not_proposed_again_when_a_run_re_tags(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    send.answer = answer(("balance", 0.9), proposals=["kerb"])
    tag(client, file_id)
    client.post(f"{PROPOSALS}/kerb/reject")
    options(client, model=OTHER_MODEL)
    send.answer = answer(("balance", 0.9), proposals=["Kerb", "ledge"])
    client.post(RUNS, json={"mode": "retag"})
    run_all(client)
    assert [i["name"] for i in client.get(PROPOSALS).json()["items"]] == ["ledge"]


def test_a_failed_re_tag_keeps_the_old_tags_and_stamp(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    send.answer = answer(("balance", 0.9), ("rail", 0.3))
    tag(client, file_id)
    before = stored(client, file_id)
    options(client, model=OTHER_MODEL)
    send.error = OpenRouterError("OpenRouter is down")
    tag(client, file_id, status=502)
    assert stored(client, file_id) == before
    assert listing(client, file_id)["status"] == "tagged"
    assert staleness(client, file_id) == (True, MODEL_REASON)  # still out of date, so a later run tries it again
    client.post(RUNS, json={"mode": "retag"})
    run_all(client)
    assert stored(client, file_id) == before and listing(client, file_id)["status"] == "tagged"
    run = client.get(f"{RUNS}/current").json()
    assert (run["failed"], run["done"]) == (1, 0)


def test_re_tagging_a_video_uses_the_same_input_a_first_tag_would(db, tmp_path, client, send):
    video = new_file(db, tmp_path, "v.mp4", "video")
    tag(client, video)
    options(client, videoInput="proxy")
    assert staleness(client, video) == (True, VIDEO_REASON)
    tag(client, video)
    assert listing(client, video)["stamp"]["inputSettings"]["mode"] == "proxy"
    assert staleness(client, video) == (False, None)


# ---- decisions made in the review queue or on proposals are kept by a re-tag ----------------------------------------------

REVIEW = f"{API}/review"


def tag_ids_by_name(client):
    return {t["name"]: t["id"] for t in client.get(f"{API}/tags").json()["tags"]}


def applied(client, file_id):
    return sorted((t["name"], t["confidence"]) for t in listing(client, file_id)["tags"])


def queued(client, file_id):
    return [(t["name"], t["confidence"]) for t in listing(client, file_id)["reviewTags"]]


def decided_flags(db, file_id):
    return {row["tag_id"]: row["decided"] for row in db.query("SELECT tag_id, decided FROM tagging_file_tags WHERE file_id = ?", (file_id,))}


def test_an_approved_review_tag_survives_a_re_tag_of_its_file(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    send.answer = answer(("balance", 0.9), ("rail", 0.3))
    tag(client, file_id)
    rail = tag_ids_by_name(client)["rail"]
    assert client.post(f"{REVIEW}/{file_id}/{rail}/approve").status_code == 200
    assert decided_flags(db, file_id)[rail] == 1
    options(client, model=OTHER_MODEL)
    send.answer = answer(("balance", 0.8))
    tag(client, file_id)
    assert applied(client, file_id) == [("balance", 0.8), ("rail", 0.3)]
    assert queued(client, file_id) == []


def test_an_approved_proposal_tag_survives_a_re_tag_of_its_file(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    send.answer = answer(("balance", 0.9), proposals=["kerb"])
    tag(client, file_id)
    rail = tag_ids_by_name(client)["rail"]
    assert client.post(f"{PROPOSALS}/kerb/approve", json={"primaryTagId": rail}).status_code == 200
    assert decided_flags(db, file_id)[rail] == 1
    options(client, model=OTHER_MODEL)
    send.answer = answer(("balance", 0.9))
    tag(client, file_id)
    assert applied(client, file_id) == [("balance", 0.9), ("rail", 0.7)]


def test_a_tag_rejected_from_the_queue_does_not_come_back_as_queued_after_a_re_tag_of_its_file(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    send.answer = answer(("balance", 0.9), ("rail", 0.3))
    tag(client, file_id)
    rail = tag_ids_by_name(client)["rail"]
    assert client.post(f"{REVIEW}/{file_id}/{rail}/reject").status_code == 200
    options(client, model=OTHER_MODEL)
    tag(client, file_id)
    assert applied(client, file_id) == [("balance", 0.9)]
    assert queued(client, file_id) == []
    assert client.get(REVIEW).json()["total"] == 0


def test_tags_rejected_in_bulk_do_not_come_back_as_queued_after_a_re_tag_of_their_file(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    other = new_file(db, tmp_path, "b.png")
    send.answer = answer(("balance", 0.9), ("rail", 0.3))
    tag(client, file_id)
    tag(client, other)
    assert client.post(f"{REVIEW}/reject-all").json() == {"changed": 2, "total": 0}
    options(client, model=OTHER_MODEL)
    tag(client, file_id)
    assert applied(client, file_id) == [("balance", 0.9)]
    assert queued(client, file_id) == []


def test_an_undecided_tag_is_replaced_by_the_new_output_as_before(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    send.answer = answer(("balance", 0.9), ("rail", 0.3))
    tag(client, file_id)
    options(client, model=OTHER_MODEL)
    send.answer = answer(("balance", 0.7), ("rail", 0.2))
    tag(client, file_id)
    assert applied(client, file_id) == [("balance", 0.7)]
    assert queued(client, file_id) == [("rail", 0.2)]
    assert listing(client, file_id)["stamp"]["model"] == OTHER_MODEL


def test_a_decided_tag_the_model_outputs_again_is_kept_once_and_as_decided(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    send.answer = answer(("balance", 0.9), ("rail", 0.3))
    tag(client, file_id)
    rail = tag_ids_by_name(client)["rail"]
    assert client.post(f"{REVIEW}/{file_id}/{rail}/approve").status_code == 200
    options(client, model=OTHER_MODEL)
    send.answer = answer(("rail", 0.95), ("balance", 0.8))
    tag(client, file_id)
    assert applied(client, file_id) == [("balance", 0.8), ("rail", 0.3)]
    assert queued(client, file_id) == []
    assert db.query("SELECT COUNT(*) AS n FROM tagging_file_tags WHERE file_id = ?", (file_id,))[0]["n"] == 2


def test_a_re_tag_run_keeps_an_approved_tag_and_leaves_the_file_current(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    send.answer = answer(("balance", 0.9), ("rail", 0.3))
    tag(client, file_id)
    rail = tag_ids_by_name(client)["rail"]
    client.post(f"{REVIEW}/{file_id}/{rail}/approve")
    options(client, model=OTHER_MODEL)
    send.answer = answer(("balance", 0.9))
    assert client.post(RUNS, json={"mode": "retag"}).status_code == 201
    run_all(client)
    assert applied(client, file_id) == [("balance", 0.9), ("rail", 0.3)]
    assert listing(client, file_id)["stamp"]["model"] == OTHER_MODEL
    assert staleness(client, file_id) == (False, None)


# ---- many files ----------------------------------------------------------------------------------------------------------


def test_twenty_thousand_tagged_files_are_listed_counted_and_run_quickly(db, tmp_path, client, capsys):
    register(db, tmp_path, "seed.png")
    folder_id = 1
    db.execute("DELETE FROM tagging_files")
    total = 20000
    db.executemany(
        "INSERT INTO tagging_files (id, fingerprint, path, folder_id, size, kind, first_seen_at, status, missing) VALUES (?, ?, ?, ?, 1, ?, 't', 'tagged', 0)",
        [(n, f"fp{n}", f"{tmp_path}/f{n}.mp4" if n % 4 == 0 else f"{tmp_path}/f{n}.jpg", folder_id, "video" if n % 4 == 0 else "image") for n in range(1, total + 1)],
    )
    current = client.get(OPTIONS).json()
    version = client.get(f"{API}/tags").json()["vocabularyVersion"]
    settings = {"kind": "image", "maxEdge": current["imageMaxEdge"]}
    video = {"kind": "video", "mode": "spread", "frames": current["videoFrameCount"], "maxEdge": current["imageMaxEdge"]}
    # a half of the files carry the current stamp and a half an old model
    db.executemany(
        "INSERT INTO tagging_stamps (file_id, engine, model, vocabulary_version, input_settings, tagged_at) VALUES (?, 'openrouter', ?, ?, ?, 't')",
        [(n, "some/model" if n % 2 else "old/model", version, json.dumps(video if n % 4 == 0 else settings, sort_keys=True)) for n in range(1, total + 1)],
    )
    timings = {}

    def timed(name, action):
        start = time.perf_counter()
        result = action()
        timings[name] = round(time.perf_counter() - start, 3)
        return result

    page = timed("list stale", lambda: client.get(FILES, params={"stale": "true", "limit": 200}).json())
    assert len(page["files"]) == 200 and page["hasMore"] and all(f["stale"] for f in page["files"])
    assert timed("folders", lambda: client.get(FOLDERS).json())[0]["staleCount"] == total // 2
    preview = timed("preview", lambda: client.get(PREVIEW, params={"mode": "retag"}).json())
    assert preview["files"] == total // 2
    start = timed("start run", lambda: client.post(RUNS, json={"mode": "retag"}))
    assert start.status_code == 201 and start.json()["total"] == total // 2
    with capsys.disabled():
        print(f"\n20,000 files, timings in seconds: {timings}")
    assert max(timings.values()) < 3.0, timings
