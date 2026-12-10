from collector_server.tagging.options_repository import TaggingOptionsRepository

from .support import make_client

OPTIONS = "/api/tagging/options"


def test_options_start_with_their_defaults(db):
    assert make_client(db).get(OPTIONS).json() == {"maxTags": 5, "imageMaxEdge": 1024, "threshold": 0.6, "model": None, "videoFrameMode": "spread", "videoFrameCount": 6, "videoFramePosition": 50, "defaultModel": "some/model"}


def test_options_can_be_changed_one_at_a_time_and_are_kept(db):
    client = make_client(db)
    assert client.patch(OPTIONS, json={"maxTags": 3}).json() == {"maxTags": 3, "imageMaxEdge": 1024, "threshold": 0.6, "model": None, "videoFrameMode": "spread", "videoFrameCount": 6, "videoFramePosition": 50, "defaultModel": "some/model"}
    assert client.patch(OPTIONS, json={"imageMaxEdge": 512}).json() == {"maxTags": 3, "imageMaxEdge": 512, "threshold": 0.6, "model": None, "videoFrameMode": "spread", "videoFrameCount": 6, "videoFramePosition": 50, "defaultModel": "some/model"}
    assert TaggingOptionsRepository(db).get().image_max_edge == 512  # a new repository over the same database sees them


def test_options_out_of_range_are_refused_with_a_plain_message(db):
    client = make_client(db)
    response = client.patch(OPTIONS, json={"maxTags": 0})
    assert response.status_code == 400
    assert "Tags per file" in response.json()["detail"]
    assert client.patch(OPTIONS, json={"imageMaxEdge": 10}).status_code == 400
    assert client.get(OPTIONS).json() == {"maxTags": 5, "imageMaxEdge": 1024, "threshold": 0.6, "model": None, "videoFrameMode": "spread", "videoFrameCount": 6, "videoFramePosition": 50, "defaultModel": "some/model"}


VIDEO_DEFAULTS = {"videoFrameMode": "spread", "videoFrameCount": 6, "videoFramePosition": 50}


def test_video_options_start_with_their_defaults(db):
    body = make_client(db).get(OPTIONS).json()
    assert {key: body[key] for key in VIDEO_DEFAULTS} == VIDEO_DEFAULTS


def test_video_options_can_be_changed_and_are_kept(db):
    client = make_client(db)
    body = client.patch(OPTIONS, json={"videoFrameMode": "single", "videoFrameCount": 12, "videoFramePosition": 33.5}).json()
    assert (body["videoFrameMode"], body["videoFrameCount"], body["videoFramePosition"]) == ("single", 12, 33.5)
    options = TaggingOptionsRepository(db).get()
    assert (options.video_frame_mode, options.video_frame_count, options.video_frame_position) == ("single", 12, 33.5)
    assert client.patch(OPTIONS, json={"maxTags": 2}).json()["videoFrameCount"] == 12  # others are left alone


def test_video_frame_count_accepts_two_to_sixteen_only(db):
    client = make_client(db)
    for good in (2, 16):
        assert client.patch(OPTIONS, json={"videoFrameCount": good}).status_code == 200
    for bad in (1, 0, 17, -4):
        response = client.patch(OPTIONS, json={"videoFrameCount": bad})
        assert response.status_code == 400 and "Frames per video" in response.json()["detail"]
    assert client.get(OPTIONS).json()["videoFrameCount"] == 16


def test_video_frame_position_accepts_zero_to_one_hundred_only(db):
    client = make_client(db)
    for good in (0, 100, 12.5):
        assert client.patch(OPTIONS, json={"videoFramePosition": good}).status_code == 200
    for bad in (-1, 100.5, "50", True, None):
        if bad is None:
            continue
        assert client.patch(OPTIONS, json={"videoFramePosition": bad}).status_code == 400, bad
    assert client.get(OPTIONS).json()["videoFramePosition"] == 12.5


def test_video_frame_mode_is_spread_or_single_only(db):
    client = make_client(db)
    assert client.patch(OPTIONS, json={"videoFrameMode": "single"}).status_code == 200
    for bad in ("proxy", "", 3, True, ["spread"]):
        response = client.patch(OPTIONS, json={"videoFrameMode": bad})
        assert response.status_code == 400, bad
    assert client.get(OPTIONS).json()["videoFrameMode"] == "single"


def test_a_bad_video_option_changes_nothing_even_beside_good_ones(db):
    client = make_client(db)
    assert client.patch(OPTIONS, json={"maxTags": 3, "videoFrameCount": 99}).status_code == 400
    body = client.get(OPTIONS).json()
    assert body["maxTags"] == 5 and body["videoFrameCount"] == 6
