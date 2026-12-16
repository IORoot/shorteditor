import io
import json
from datetime import datetime, timezone
import urllib.error
import urllib.parse

import pytest

from collector_server.production.postiz_client import (
    Channel, ChannelPost, EnqueuedPost, GroupPost, ListedPost, Media, PostizClient, PostizError, PostizNeedsUpdate, PostizPostsGone, PostizRefusal, PostizUnclear, base_url,
)

KEY = "SECRETKEY"


class FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self._body


class FakeOpener:
    """Records each request and answers from a queue: bytes, dicts and lists become JSON, exceptions are raised."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse(answer if isinstance(answer, bytes) else json.dumps(answer).encode())


def client(*answers):
    opener = FakeOpener(*answers)
    return PostizClient("postiz.example", KEY, opener=opener), opener


def body_of(request):
    return json.loads(request.data.decode())


def test_base_url_forms():
    for raw in ["https://postiz.example", "postiz.example", "postiz.example/", "https://postiz.example/api", "https://postiz.example/api/public/v1"]:
        assert base_url(raw) == "https://postiz.example/api"


def test_local_address_may_be_plain_http_on_a_private_network():
    for raw in ["192.168.1.20:5000", "http://192.168.1.20:5000", "http://192.168.1.20:5000/api", "100.101.102.103:5000", "omarchy:5000", "omarchy.tail1234.ts.net:5000", "localhost:5000", "http://10.0.0.5:5000/"]:
        assert base_url(raw, local=True).startswith("http://") and base_url(raw, local=True).endswith(":5000/api")
    assert base_url("https://postiz.example", local=True) == "https://postiz.example/api"


def test_client_accepts_a_saved_local_address():
    postiz, opener = client([])
    local = PostizClient("http://hermes:4007/api", KEY, opener)
    local.channels()
    assert opener.requests[0].full_url == "http://hermes:4007/api/public/v1/integrations"


def test_plain_http_is_refused_for_public_hosts_even_as_local():
    for raw in ["http://postiz.example", "http://8.8.8.8:5000"]:
        with pytest.raises(PostizError):
            base_url(raw, local=True)


def test_requests_carry_agreed_headers():
    postiz, opener = client([])
    postiz.channels()
    request = opener.requests[0]
    assert request.get_header("User-agent") == "ldnpk-video-editor/1.0"
    assert request.get_header("Authorization") == KEY


def test_channels_skips_disabled_and_reads_identifier():
    postiz, opener = client([
        {"id": "a", "name": "London Parkour", "identifier": "instagram", "disabled": False},
        {"id": "b", "name": "Old", "identifier": "facebook", "disabled": True},
    ])
    channels = postiz.channels()
    assert [(c.id, c.identifier) for c in channels] == [("a", "instagram")]
    assert opener.requests[0].full_url == "https://postiz.example/api/public/v1/integrations"


def test_folders_skips_deleted():
    postiz, opener = client([{"id": "f1", "name": "Class Clips - Sat", "deletedAt": None}, {"id": "f2", "name": "Gone", "deletedAt": "2026-01-01"}])
    assert [f.name for f in postiz.folders()] == ["Class Clips - Sat"]
    assert opener.requests[0].full_url == "https://postiz.example/api/media/folders"


def test_upload_then_move_use_v2_paths(tmp_path):
    video = tmp_path / "out.mp4"
    video.write_bytes(b"VIDEO")
    postiz, opener = client({"id": "m1", "path": "https://x/m1.mp4", "status": "ready"}, {})
    media = postiz.upload(str(video))
    postiz.move(media.id, "f1")
    assert media == Media(id="m1", path="https://x/m1.mp4")
    assert opener.requests[0].full_url.endswith("/api/public/v1/upload")
    assert b"VIDEO" in opener.requests[0].data and b"video/mp4" in opener.requests[0].data
    assert opener.requests[1].full_url.endswith("/api/media/move")
    assert body_of(opener.requests[1]) == {"id": "m1", "folderId": "f1"}


def test_enqueue_body_matches_v2():
    postiz, opener = client({"id": "q1", "group": "g1"})
    result = postiz.enqueue("p1", "draft", "Hello", Media("m1", "https://x/m1.mp4"), [
        ChannelPost("c1", "instagram", {"post_type": "post", "collaborators": [], "is_trial_reel": False}),
        ChannelPost("c2", "youtube", {"title": "Hello", "type": "public"}),
    ])
    assert (result.id, result.group) == ("q1", "g1")
    request = opener.requests[0]
    assert request.full_url.endswith("/api/pipelines/enqueue")
    body = body_of(request)
    assert body["pipelineId"] == "p1"
    assert body["post"]["type"] == "draft" and body["post"]["tags"] == [] and body["post"]["shortLink"] is False
    first, second = body["post"]["posts"]
    assert first["integration"] == {"id": "c1"}
    assert first["value"] == [{"content": "Hello", "image": [{"id": "m1", "path": "https://x/m1.mp4"}]}]
    assert first["settings"] == {"__type": "instagram", "post_type": "post", "collaborators": [], "is_trial_reel": False}
    assert second["settings"]["__type"] == "youtube" and second["settings"]["title"] == "Hello"


def test_enqueue_sends_schedule_type_when_asked():
    postiz, opener = client({"id": "q1", "group": "g1"})
    postiz.enqueue("p1", "schedule", "Hi", Media("m1", "p"), [])
    assert body_of(opener.requests[0])["post"]["type"] == "schedule"


def test_schedule_posts_at_a_fixed_time_on_the_calendar_not_a_pipeline():
    postiz, opener = client([{"postId": "sp1", "integration": {"id": "c1"}, "group": "g9"}])
    when = datetime(2030, 1, 1, 10, 2, tzinfo=timezone.utc)
    result = postiz.schedule("draft", when, "Hello", Media("m1", "https://x/m1.mp4"), [
        ChannelPost("c1", "instagram", {"post_type": "post", "collaborators": [], "is_trial_reel": False}),
    ])
    request = opener.requests[0]
    assert request.full_url.endswith("/api/public/v1/posts")
    body = body_of(request)
    assert body["type"] == "draft" and body["date"] == "2030-01-01T10:02:00.000Z" and "pipelineId" not in body
    assert body["posts"][0]["integration"] == {"id": "c1"}
    assert (result.group, [post.id for post in result.posts]) == ("g9", ["sp1"])


def test_schedule_with_no_post_back_is_unclear():
    postiz, _ = client([])
    with pytest.raises(PostizUnclear):
        postiz.schedule("schedule", datetime(2030, 1, 1, tzinfo=timezone.utc), "Hi", Media("m1", "p"), [])


def test_http_error_is_postiz_error_without_key():
    error = urllib.error.HTTPError("u", 400, "Bad", {}, io.BytesIO(f"bad key {KEY}".encode()))
    postiz, _ = client(error)
    with pytest.raises(PostizError) as caught:
        postiz.channels()
    assert not isinstance(caught.value, PostizUnclear)
    assert "400" in str(caught.value) and KEY not in str(caught.value)


def test_network_error_after_send_is_unclear():
    postiz, _ = client(urllib.error.URLError("boom"))
    with pytest.raises(PostizUnclear):
        postiz.enqueue("p1", "draft", "Hi", Media("m1", "p"), [])


def test_network_error_on_a_read_is_a_plain_error():
    postiz, _ = client(urllib.error.URLError("boom"))
    with pytest.raises(PostizError) as caught:
        postiz.channels()
    assert not isinstance(caught.value, PostizUnclear)


def test_unreadable_answer_is_unclear():
    postiz, _ = client(b"<html>not json</html>")
    with pytest.raises(PostizUnclear):
        postiz.enqueue("p1", "draft", "Hi", Media("m1", "p"), [])


def test_enqueue_without_id_is_unclear():
    postiz, _ = client({})
    with pytest.raises(PostizUnclear):
        postiz.enqueue("p1", "draft", "Hi", Media("m1", "p"), [])


def test_upload_without_ready_media_is_an_error(tmp_path):
    video = tmp_path / "out.mp4"
    video.write_bytes(b"V")
    postiz, _ = client({"status": "failed"})
    with pytest.raises(PostizError):
        postiz.upload(str(video))


def http_error(code):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b"gateway"))


@pytest.mark.parametrize("code", [500, 502, 504, 524, 408])
def test_a_server_error_after_a_post_is_unclear(code):
    postiz, _ = client(http_error(code))
    with pytest.raises(PostizUnclear):
        postiz.enqueue("p1", "draft", "Hi", Media("m1", "p"), [])


def test_a_server_error_on_a_read_and_a_429_on_a_post_are_plain_refusals():
    postiz, _ = client(http_error(502))
    with pytest.raises(PostizError) as caught:
        postiz.channels()
    assert not isinstance(caught.value, PostizUnclear)
    postiz, _ = client(http_error(429))
    with pytest.raises(PostizError) as caught:
        postiz.enqueue("p1", "draft", "Hi", Media("m1", "p"), [])
    assert not isinstance(caught.value, PostizUnclear)


def test_pipelines_are_listed_with_their_channels():
    postiz, opener = client([{"id": "p1", "name": "Coach Diaries", "channels": [{"id": "c1", "name": "LP", "identifier": "youtube", "settings": {"rules": "x"}}]}])
    (pipeline,) = postiz.pipelines()
    assert (pipeline.id, pipeline.name) == ("p1", "Coach Diaries")
    assert [(c.id, c.identifier) for c in pipeline.channels] == [("c1", "youtube")]
    assert opener.requests[0].full_url == "https://postiz.example/api/public/v1/pipelines"


def test_enqueue_returns_the_post_id_for_each_channel():
    postiz, _ = client({"id": "q1", "group": "g1", "posts": [{"id": "p1", "integration": {"id": "c1"}}, {"id": "p2", "integration": {"id": "c2"}}]})
    result = postiz.enqueue("p1", "draft", "Hi", Media("m1", "p"), [])
    assert result.posts == [EnqueuedPost(id="p1", integration="c1"), EnqueuedPost(id="p2", integration="c2")]


def test_enqueue_without_posts_still_works_on_an_older_server():
    postiz, _ = client({"id": "q1", "group": "g1"})
    result = postiz.enqueue("p1", "draft", "Hi", Media("m1", "p"), [])
    assert (result.id, result.group, result.posts) == ("q1", "g1", [])


def test_group_posts_returns_main_posts_only_with_state_date_channel_and_image():
    main = {
        "id": "p1", "state": "QUEUE", "publishDate": "2026-12-01T10:00:00.000Z",
        "integration": {"id": "c1", "providerIdentifier": "instagram", "name": "London Parkour"},
        "image": [{"id": "m1", "path": "https://x/m1.mp4"}],
    }
    comment = dict(main, id="p2", parentPostId="p1")
    postiz, opener = client({"posts": [main, comment]})
    (post,) = postiz.group_posts("g1")
    assert post == GroupPost(
        id="p1", state="QUEUE", publish_date="2026-12-01T10:00:00.000Z",
        channel=Channel(id="c1", name="London Parkour", identifier="instagram"), image=[Media("m1", "https://x/m1.mp4")],
    )
    assert opener.requests[0].full_url == "https://postiz.example/api/public/v1/posts/group/g1"


def test_group_404_for_unknown_group_means_posts_gone():
    postiz, _ = client(http_error_with(404, b'{"message":"Posts not found","statusCode":404}'))
    with pytest.raises(PostizPostsGone):
        postiz.group_posts("g1")


def test_group_404_for_a_missing_route_means_postiz_needs_updating():
    body = b'{"message":"Cannot GET /public/v1/posts/group/g1","error":"Not Found","statusCode":404}'
    postiz, _ = client(http_error_with(404, body))
    with pytest.raises(PostizNeedsUpdate) as caught:
        postiz.group_posts("g1")
    assert not isinstance(caught.value, PostizPostsGone)


def test_replace_sends_one_media_item_and_returns_the_post_id():
    postiz, opener = client({"postId": "p1", "publishDate": "2026-12-01T10:00:00.000Z"})
    assert postiz.replace_media("p1", Media("m2", "https://x/m2.mp4")) == "p1"
    request = opener.requests[0]
    assert request.get_method() == "PUT"
    assert request.full_url == "https://postiz.example/api/public/v1/posts/p1/attachments"
    assert body_of(request) == {"attachments": [{"id": "m2", "path": "https://x/m2.mp4"}]}


def test_replace_400_is_a_refusal_naming_the_reason():
    postiz, _ = client(http_error_with(400, b'{"message":"Post is already published"}'))
    with pytest.raises(PostizRefusal) as caught:
        postiz.replace_media("p1", Media("m2", "p"))
    assert caught.value.reason == "Post is already published"
    assert "Post is already published" in str(caught.value)


def test_replace_without_a_post_id_in_the_answer_is_unclear():
    postiz, _ = client({})
    with pytest.raises(PostizUnclear):
        postiz.replace_media("p1", Media("m2", "p"))


def test_replace_with_an_unreadable_answer_is_unclear():
    postiz, _ = client(b"<html>gateway</html>")
    with pytest.raises(PostizUnclear):
        postiz.replace_media("p1", Media("m2", "p"))


def test_replace_server_error_is_unclear():
    postiz, _ = client(http_error(502))
    with pytest.raises(PostizUnclear):
        postiz.replace_media("p1", Media("m2", "p"))


def http_error_with(code, body):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(body))


def test_posts_between_lists_posts_with_content_state_group_channel_and_date():
    postiz, opener = client({"posts": [{"id": "p1", "content": "Saturday class", "state": "QUEUE", "group": "g1", "integration": {"id": "c1"}, "publishDate": "2030-01-01T10:00:00Z"}]})
    (post,) = postiz.posts_between("2026-11-21T10:00:00+00:00", "2027-11-21T10:00:00+00:00")
    assert post == ListedPost("p1", "Saturday class", "QUEUE", "g1", "c1", "2030-01-01T10:00:00Z")
    url = urllib.parse.urlsplit(opener.requests[0].full_url)
    assert (url.path, urllib.parse.parse_qs(url.query)) == ("/api/public/v1/posts", {"startDate": ["2026-11-21T10:00:00+00:00"], "endDate": ["2027-11-21T10:00:00+00:00"]})


def test_posts_between_with_an_unreadable_answer_is_an_error_not_an_empty_list():
    postiz, _ = client({"message": "no posts key"})
    with pytest.raises(PostizError):
        postiz.posts_between("2026-11-21T10:00:00+00:00", "2027-11-21T10:00:00+00:00")
