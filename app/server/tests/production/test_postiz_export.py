import hashlib
from dataclasses import replace

import pytest

from collector_server.production.export_repository import ExportRepository
from collector_server.production.pieces import VideoData
from collector_server.production.postiz_client import Channel, Enqueued, EnqueuedPost, GroupPost, ListedPost, Media, PostizError, PostizNeedsUpdate, PostizPostsGone, PostizRefusal, PostizUnclear
from collector_server.production.repositories import BatchRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.stage_api import POST_AS_NEW, SKIP, BlockedError, StageError
from collector_server.production.stages.postiz_export import POST_IT, STAGE, TRY_AGAIN, caption_labels, channel_defaults, render_caption
from tests.production.helpers import make_ctx

NOW = "2026-11-21T10:00:00+00:00"
LABELS = {"name": "Saturday class", "id": "7", "date": "2026-11-21"}
INSTAGRAM = {"id": "c1", "identifier": "instagram", "name": "London Parkour", "settings": {"post_type": "reel", "collaborators": [], "is_trial_reel": False}}
YOUTUBE = {"id": "c2", "identifier": "youtube", "name": "Channel", "settings": {"title": "", "type": "public"}}
FUTURE = "2030-01-01T10:00:00Z"
PAST = "2020-01-01T10:00:00Z"
ORIGINAL = Media("m1", "https://x/m1.mp4")  # the video the first run posted; the fake upload answers with it too
ELSEWHERE = Media("other", "https://x/other.mp4")  # a video the card did not post
INSTAGRAM_POST = GroupPost("p1", "QUEUE", FUTURE, Channel("c1", "London Parkour", "instagram"), [ORIGINAL])
YOUTUBE_POST = GroupPost("p2", "QUEUE", FUTURE, Channel("c2", "Studio", "youtube"), [ORIGINAL])


class FakeClient:
    def __init__(self):
        self.calls = []
        self.upload_error = self.enqueue_error = self.move_error = self.group_error = None
        self.upload_id = "m1"  # the media ID the next upload answers with
        self.posts = [INSTAGRAM_POST, YOUTUBE_POST]  # what the group lookup finds
        self.replace_errors = {}  # post ID -> the error that replacing it raises
        self.listed = []  # what the search of posts in a date window finds
        self.list_error = None
        self.schedule_error = None

    def posts_between(self, start, end):
        self.calls.append(("posts_between", start, end))
        if self.list_error:
            raise self.list_error
        return list(self.listed)

    def upload(self, path):
        self.calls.append(("upload", path))
        if self.upload_error:
            raise self.upload_error
        return Media(self.upload_id, f"https://x/{self.upload_id}.mp4")

    def move(self, media_id, folder_id):
        self.calls.append(("move", media_id, folder_id))
        if self.move_error:
            raise self.move_error

    def enqueue(self, pipeline_id, post_type, caption, media, channels):
        self.calls.append(("enqueue", pipeline_id, post_type, caption, media, [(c.id, c.identifier, dict(c.settings)) for c in channels]))
        if self.enqueue_error:
            raise self.enqueue_error
        return Enqueued("q1", "g1", posts=[EnqueuedPost("p1", "c1"), EnqueuedPost("p2", "c2")])

    def schedule(self, post_type, when, caption, media, channels):
        self.calls.append(("schedule", post_type, when, caption, media, [(c.id, c.identifier, dict(c.settings)) for c in channels]))
        if self.schedule_error:
            raise self.schedule_error
        return Enqueued("s1", "g2", posts=[EnqueuedPost("sp1", "c1")])

    def group_posts(self, group):
        self.calls.append(("group_posts", group))
        if self.group_error:
            raise self.group_error
        return list(self.posts)

    def replace_media(self, post_id, media):
        self.calls.append(("replace_media", post_id, media.id))
        if self.replace_errors.get(post_id):
            raise self.replace_errors[post_id]
        self.posts = [replace(post, image=[media]) if post.id == post_id else post for post in self.posts]  # the post now shows the new video
        return post_id

    @property
    def names(self):
        return [call[0] for call in self.calls]


class Env:
    def __init__(self, db, tmp_path):
        ensure_schema(db)
        batch = BatchRepository(db).create("Saturday class", str(tmp_path), 1, [], "any", str(tmp_path / "o"), NOW)
        self.passes = PassRepository(db)
        self.card = self.passes.create(batch.id, NOW)
        self.other = self.passes.create(batch.id, NOW, folder=str(tmp_path / "other"))
        self.exports = ExportRepository(db, lambda: NOW)
        self.client = FakeClient()
        self.log = []
        self.video_path = tmp_path / "final.mp4"
        self.video_path.write_bytes(b"the finished video")
        self.video = VideoData(path=str(self.video_path), duration=2.0, size_bytes=18)
        self.tmp_path = tmp_path

    def ctx(self, card=None, connected=True):
        ctx = make_ctx(self.tmp_path, log=self.log)
        ctx.log = self.log.append
        ctx.exports = self.exports
        ctx.card_id = (card or self.card).id
        ctx.labels = dict(LABELS)
        ctx.postiz = (lambda: self.client) if connected else (lambda: None)
        return ctx

    def run(self, card=None, connected=True, **settings):
        values = {"folderId": "f1", "pipelineId": "p1", "channels": [INSTAGRAM, YOUTUBE], **settings}
        return STAGE.run(self.video, STAGE.settings_model(**values), self.ctx(card, connected))

    def sha(self):
        return hashlib.sha256(self.video_path.read_bytes()).hexdigest()


@pytest.fixture
def env(db, tmp_path):
    return Env(db, tmp_path)


def test_stage_shape():
    assert (STAGE.key, STAGE.position, STAGE.transitions) == ("postiz_export", "last", {"video": "video"})


def test_render_caption_tags_and_unknown_tag():
    assert render_caption("{{name}} #{{id}} on {{date}}", LABELS) == "Saturday class #7 on 2026-11-21"
    assert render_caption("{{ name }}", LABELS) == "Saturday class"
    with pytest.raises(StageError, match="colour"):
        render_caption("{{colour}}", LABELS)


def test_channel_defaults_for_instagram_youtube_other():
    assert channel_defaults("instagram") == {"post_type": "post", "collaborators": [], "is_trial_reel": False}
    assert channel_defaults("youtube") == {"title": "", "type": "public"}
    assert channel_defaults("facebook") == {}


def test_a_worker_batch_uploads_and_hashes_the_nas_copy(env):
    nas = env.tmp_path / "nas.mp4"
    nas.write_bytes(b"the copy on the nas")
    env.video = env.video.model_copy(update={"nas_path": str(nas)})  # the worker's own path is not readable here
    env.video_path.unlink()
    env.run()
    assert ("upload", str(nas)) in env.client.calls
    assert env.exports.for_card(env.card.id).sha256 == hashlib.sha256(b"the copy on the nas").hexdigest()


def test_auto_uploads_moves_and_queues(env):
    result = env.run()
    assert result is env.video
    assert env.client.names == ["upload", "move", "enqueue"]
    assert env.client.calls[1] == ("move", "m1", "f1")
    _, pipeline, post_type, caption, media, channels = env.client.calls[2]
    assert (pipeline, post_type, caption, media) == ("p1", "schedule", "Saturday class", Media("m1", "https://x/m1.mp4"))
    assert channels[0] == ("c1", "instagram", {"post_type": "reel", "collaborators": [], "is_trial_reel": False})
    assert channels[1] == ("c2", "youtube", {"title": "Saturday class", "type": "public"})  # an empty YouTube title uses the caption
    record = env.exports.for_card(env.card.id)
    assert (record.status, record.media_id, record.queue_id, record.pipeline_id, record.folder, record.post_type) == ("queued", "m1", "q1", "p1", "f1", "schedule")
    assert record.sha256 == env.sha() and record.caption == "Saturday class"


def test_post_type_draft_is_sent(env):
    env.run(postType="draft")
    assert env.client.calls[2][2] == "draft"


def test_upload_only_never_enqueues(env):
    env.run(mode="upload_only")
    assert env.client.names == ["upload", "move"]
    assert env.exports.for_card(env.card.id).status == "uploaded"


def test_a_failed_move_does_not_stop_the_post(env):
    env.client.move_error = PostizUnclear("Postiz said 500 for /media/move")
    env.run()
    assert env.client.names == ["upload", "move", "enqueue"]
    assert env.exports.for_card(env.card.id).status == "queued"
    assert any("could not move" in line.lower() for line in env.log)


def test_no_folder_skips_the_move(env):
    env.run(folderId=None)
    assert env.client.names == ["upload", "enqueue"]


def test_no_pipeline_or_no_channels_skips_queue_with_log(env):
    env.run(pipelineId=None)
    assert env.client.names == ["upload", "move"] and any("queue" in line.lower() and "skipped" in line.lower() for line in env.log)
    env.client.calls.clear()
    env.log.clear()
    env.video_path.write_bytes(b"another video")
    env.run(card=env.other, channels=[])
    assert env.client.names == ["upload", "move"] and any("skipped" in line.lower() for line in env.log)


def test_manual_mode_asks_the_runner_to_hold_the_card_for_approval(env):
    assert STAGE.holds_for_approval(STAGE.settings_model(approval="manual")) is True
    assert STAGE.holds_for_approval(STAGE.settings_model(approval="auto")) is False
    env.run(approval="manual", caption="Hello {{name}}")  # the stage itself never waits: the runner stops before it
    assert env.client.calls[2][3] == "Hello Saturday class"


def test_a_caption_set_on_the_card_is_used(env):
    env.run(caption_override="My own words")
    assert env.client.calls[2][3] == "My own words"
    assert env.exports.for_card(env.card.id).caption == "My own words"


def test_unclear_blocks_and_second_run_without_choice_calls_nothing(env):
    env.client.enqueue_error = PostizUnclear("no queue id")
    with pytest.raises(BlockedError) as blocked:
        env.run()
    assert blocked.value.choices == [TRY_AGAIN]
    assert env.exports.for_card(env.card.id).status == "unclear"
    env.client.calls.clear()
    with pytest.raises(BlockedError):
        env.run()
    assert env.client.calls == []


def test_try_again_after_the_user_checked_clears_the_record_and_posts(env):
    env.client.enqueue_error = PostizUnclear("no queue id")
    with pytest.raises(BlockedError):
        env.run()
    env.exports.mark_checked(env.card.id)  # what choosing the try again option does
    env.client.enqueue_error = None
    env.client.calls.clear()
    env.run(choice=TRY_AGAIN)
    assert env.client.names == ["upload", "move", "enqueue"]
    assert env.exports.for_card(env.card.id).status == "queued"


def test_a_choice_that_stays_on_the_card_never_skips_the_check_of_a_later_unclear_result(env):
    env.client.enqueue_error = PostizUnclear("no queue id")
    with pytest.raises(BlockedError):
        env.run()
    env.exports.mark_checked(env.card.id)
    with pytest.raises(BlockedError):
        env.run(choice=TRY_AGAIN)  # unclear again
    env.client.calls.clear()
    with pytest.raises(BlockedError):
        env.run(choice=TRY_AGAIN)  # the choice is still saved on the card, but nobody checked this time
    assert env.client.calls == []


def test_a_rerun_with_a_new_video_replaces_the_posts_instead_of_posting_again(env):
    env.run()
    env.client.calls.clear()
    env.video_path.write_bytes(b"re-rendered, so different bytes")
    env.run()
    assert "replace_media" in env.client.names and "enqueue" not in env.client.names


def test_the_same_video_on_a_queued_card_logs_nothing_replaced_and_sends_nothing(env):
    env.run()
    env.client.calls.clear()
    env.log.clear()
    result = env.run()
    assert result is env.video
    assert env.client.calls == [] and "Same video, nothing replaced" in env.log


def test_the_same_video_on_another_card_of_another_folder_is_a_first_post(env):
    env.run()
    env.client.calls.clear()
    env.run(card=env.other)
    assert env.client.names == ["upload", "move", "enqueue"]


def test_a_card_of_a_new_run_of_the_same_folder_replaces_instead_of_posting_again(env):
    env.run()
    env.client.calls.clear()
    env.passes.delete(env.card.id)  # Run again removes the old run's cards
    newer = env.passes.create(env.other.batch_id, NOW)
    env.video_path.write_bytes(b"another render")
    env.run(card=newer)
    assert "replace_media" in env.client.names and "enqueue" not in env.client.names


def test_refusal_is_failed_record_and_stage_error(env):
    env.client.upload_error = PostizError("Postiz said 401 for /upload")
    with pytest.raises(StageError, match="401"):
        env.run()
    assert env.exports.for_card(env.card.id).status == "failed"
    assert env.exports.for_card(env.card.id).message == "Postiz said 401 for /upload"


def test_a_failed_try_can_be_repeated(env):
    env.client.upload_error = PostizError("Postiz said 500")
    with pytest.raises(StageError):
        env.run()
    env.client.upload_error = None
    env.run()
    assert env.exports.for_card(env.card.id).status == "queued"


def test_missing_connection_is_stage_error(env):
    with pytest.raises(StageError, match="not set up"):
        env.run(connected=False)


def test_a_pipeline_may_end_with_render_then_post_iz():
    from collector_server.production.builtin import build_registry
    from collector_server.production.stage_api import StageStep
    from collector_server.production.validation import validate_pipeline

    registry = build_registry()
    keys = ["scan_folder", "order_clips", "limit_length", "join_pieces", "render_output", "postiz_export"]
    assert validate_pipeline(registry, [StageStep(key=k) for k in keys]) == []
    assert any("must be last" in m for m in validate_pipeline(registry, [StageStep(key=k) for k in [*keys, "ffmpeg"]]))


def test_export_stages_come_after_every_other_last_stage_and_only_once():
    from collector_server.production.builtin import build_registry
    from collector_server.production.stage_api import StageStep
    from collector_server.production.validation import validate_pipeline

    registry = build_registry()
    base = ["scan_folder", "order_clips", "limit_length", "join_pieces"]
    assert any("must be last" in m for m in validate_pipeline(registry, [StageStep(key=k) for k in [*base, "postiz_export", "render_output"]]))
    assert any("only be used once" in m for m in validate_pipeline(registry, [StageStep(key=k) for k in [*base, "render_output", "postiz_export", "postiz_export"]]))


DATED = r"(?P<session_date>\d{4}-\d{2}-\d{2})/(?P<class>[^/]+)"


def test_caption_uses_named_parts_of_the_source_folder():
    labels = caption_labels("{{class}} highlights from {{session_date}} on {{date}}", LABELS, DATED, "2026-11-20/Advanced/Clip 3")
    assert render_caption("{{class}} highlights from {{session_date}} on {{date}}", labels) == "Advanced highlights from 2026-11-20 on 2026-11-21"


def test_no_source_pattern_keeps_the_run_labels():
    assert caption_labels("{{name}}", LABELS, "", "anything") is LABELS


def test_source_pattern_that_does_not_match_stops_only_a_caption_that_uses_it():
    assert caption_labels("{{name}}", LABELS, DATED, "loose files") == LABELS
    with pytest.raises(StageError, match="session_date"):
        caption_labels("{{session_date}}", LABELS, DATED, "loose files")


def test_a_run_posts_the_caption_built_from_the_source_folder(env):
    ctx = env.ctx()
    ctx.source_path = "2026-11-20/Advanced/Clip 3"
    settings = STAGE.settings_model(folderId="f1", pipelineId="p1", channels=[INSTAGRAM], sourcePattern=DATED, caption="{{class}} highlights from {{session_date}}")
    STAGE.run(env.video, settings, ctx)
    assert env.exports.for_card(env.card.id).caption == "Advanced highlights from 2026-11-20"


def test_source_pattern_must_name_a_part_and_not_reuse_a_built_in_name():
    with pytest.raises(ValueError, match="Name at least one part"):
        STAGE.settings_model(sourcePattern=r"\d{4}")
    with pytest.raises(ValueError, match="built in"):
        STAGE.settings_model(sourcePattern=r"(?P<date>\d{4})")
    with pytest.raises(ValueError, match="not valid"):
        STAGE.settings_model(sourcePattern="(?P<class>[")


def test_default_folder_regex_reads_the_default_collection_folder():
    from collector_server.production.stages.postiz_export import DEFAULT_FOLDER_REGEX

    assert STAGE.settings_model().source_pattern == DEFAULT_FOLDER_REGEX
    labels = caption_labels("{{weekday}} class from {{session_date}}", LABELS, DEFAULT_FOLDER_REGEX, "2026-11-20_Fri-class")
    assert render_caption("{{weekday}} class from {{session_date}}", labels) == "Fri class from 2026-11-20"


def test_a_queued_record_keeps_the_post_ids_per_channel(env):
    env.run()
    record = env.exports.for_card(env.card.id)
    assert record.kind == "post"
    assert [(post.id, post.integration) for post in record.post_ids] == [("p1", "c1"), ("p2", "c2")]


def test_an_upload_only_record_is_an_upload_with_no_post_ids(env):
    env.run(mode="upload_only")
    record = env.exports.for_card(env.card.id)
    assert (record.status, record.kind, record.post_ids, record.queue_id) == ("uploaded", "upload", [], None)


RUN_CUT = {"apply_trims": {"trims": {"clip-a": [{"start": 1.0, "end": 2.5}]}}, "scan_folder": {"source": "take-2.mp4"}}


def test_a_queued_record_keeps_the_trims_and_source_the_run_used(env):
    ctx = env.ctx()
    ctx.overrides = RUN_CUT
    STAGE.run(env.video, STAGE.settings_model(folderId="f1", pipelineId="p1", channels=[INSTAGRAM, YOUTUBE]), ctx)
    record = env.exports.for_card(env.card.id)
    assert (record.status, record.trims, record.source) == ("queued", {"clip-a": [{"start": 1.0, "end": 2.5}]}, "take-2.mp4")


def test_a_repost_records_the_trims_and_source_of_the_new_cut(env):
    env.run()
    env.video_path.write_bytes(b"a new video")
    ctx = env.ctx()
    ctx.overrides = {"apply_trims": {"trims": {"clip-a": [{"start": 0.5, "end": 1.5}]}}}
    STAGE.run(env.video, STAGE.settings_model(folderId="f1", pipelineId="p1", channels=[INSTAGRAM, YOUTUBE]), ctx)
    record = env.exports.for_card(env.card.id)
    assert (record.kind, record.trims, record.source) == ("replace", {"clip-a": [{"start": 0.5, "end": 1.5}]}, "")


def queued_then_new_video(env):
    """The card was queued by an earlier run; the video is re-rendered, so the next run is a replace."""
    env.run()
    env.client.calls.clear()
    env.log.clear()
    env.video_path.write_bytes(b"a new video")


def test_a_queued_rerun_replaces_the_video_on_every_post_in_place_and_links_a_replace(env):
    env.run()
    first = env.exports.for_card(env.card.id)
    env.client.calls.clear()
    env.video_path.write_bytes(b"a new video")
    env.run(caption="Changed", channels=[], pipelineId=None, postType="draft")  # none of these are read on a replace
    assert env.client.names == ["group_posts", "upload", "move", "replace_media", "replace_media"]
    assert env.client.calls[-2:] == [("replace_media", "p1", "m1"), ("replace_media", "p2", "m1")]
    record = env.exports.for_card(env.card.id)
    assert (record.kind, record.replaces_id, record.status, record.queue_id) == ("replace", first.id, "queued", "q1")
    assert record.caption == "Saturday class" and record.sha256 == env.sha()
    assert [(post.id, post.integration) for post in record.post_ids] == [("p1", "c1"), ("p2", "c2")]
    assert [(state.id, state.replaced) for state in record.post_states] == [("p1", True), ("p2", True)]


def test_a_published_post_blocks_the_replace_naming_the_channel_and_sends_nothing(env):
    env.run()
    env.client.calls.clear()
    env.video_path.write_bytes(b"a new video")
    env.client.posts = [INSTAGRAM_POST, replace(YOUTUBE_POST, state="PUBLISHED")]
    with pytest.raises(BlockedError) as blocked:
        env.run()
    assert "Studio" in blocked.value.reason
    assert env.client.names == ["group_posts"]
    assert env.exports.for_card(env.card.id).status == "queued"


@pytest.mark.parametrize("post", [replace(YOUTUBE_POST, publish_date=PAST), replace(YOUTUBE_POST, state="ERROR")])
def test_a_queue_post_whose_time_has_passed_or_that_is_not_queued_or_draft_blocks_naming_the_channel(env, post):
    env.run()
    env.client.calls.clear()
    env.video_path.write_bytes(b"a new video")
    env.client.posts = [INSTAGRAM_POST, post]
    with pytest.raises(BlockedError) as blocked:
        env.run()
    assert "Studio" in blocked.value.reason
    assert env.client.names == ["group_posts"]


def test_a_partial_replace_blocks_with_each_channel_state_and_try_again_does_only_the_rest(env):
    queued_then_new_video(env)
    env.client.replace_errors = {"p2": PostizRefusal("the post is not in the queue")}
    with pytest.raises(BlockedError) as blocked:
        env.run()
    assert blocked.value.choices == [TRY_AGAIN]
    assert "London Parkour" in blocked.value.reason and "Studio" in blocked.value.reason
    record = env.exports.for_card(env.card.id)
    assert [(state.id, state.replaced) for state in record.post_states] == [("p1", True), ("p2", False)]
    env.client.replace_errors = {}
    env.client.calls.clear()
    env.run(choice=TRY_AGAIN)
    assert [call for call in env.client.calls if call[0] == "replace_media"] == [("replace_media", "p2", "m1")]
    record = env.exports.for_card(env.card.id)
    assert [(state.id, state.replaced) for state in record.post_states] == [("p1", True), ("p2", True)]


def test_a_repost_replaces_only_the_posts_on_the_original_video_and_lists_the_skipped_ones(env):
    queued_then_new_video(env)
    env.client.posts = [INSTAGRAM_POST, replace(YOUTUBE_POST, image=[ELSEWHERE])]
    env.run()
    assert env.client.names == ["group_posts", "upload", "move", "replace_media"]
    assert env.client.calls[-1] == ("replace_media", "p1", "m1")
    assert any("Studio" in line and "not on the original video" in line for line in env.log)
    record = env.exports.for_card(env.card.id)
    assert [(post.id, post.integration) for post in record.post_ids] == [("p1", "c1")]


def test_a_published_post_on_another_video_is_skipped_and_does_not_block_the_repost(env):
    queued_then_new_video(env)
    env.client.posts = [INSTAGRAM_POST, replace(YOUTUBE_POST, state="PUBLISHED", image=[ELSEWHERE])]
    env.run()
    assert env.client.names == ["group_posts", "upload", "move", "replace_media"]
    assert env.exports.for_card(env.card.id).status == "queued"


def test_a_repost_with_no_post_on_the_original_video_uploads_and_sends_nothing(env):
    queued_then_new_video(env)
    env.client.posts = [replace(INSTAGRAM_POST, image=[ELSEWHERE]), replace(YOUTUBE_POST, image=[ELSEWHERE])]
    env.run()
    assert env.client.names == ["group_posts"]
    assert any("nothing was replaced" in line.lower() for line in env.log)
    assert env.exports.for_card(env.card.id).kind == "post"


def test_try_again_after_a_partial_repost_replaces_only_the_posts_still_on_the_original_video(env):
    queued_then_new_video(env)
    env.client.upload_id = "m2"
    env.client.replace_errors = {"p2": PostizRefusal("the post is not in the queue")}
    with pytest.raises(BlockedError):
        env.run()
    env.client.replace_errors = {}
    env.client.upload_id = "m3"
    env.client.calls.clear()
    env.run(choice=TRY_AGAIN)  # p1 already shows m2 and is not touched again; p2 still shows m1, the original
    assert [call for call in env.client.calls if call[0] == "replace_media"] == [("replace_media", "p2", "m3")]


def test_an_unclear_replace_blocks_with_check_postiz_first_and_is_not_retried_unchecked(env):
    queued_then_new_video(env)
    env.client.replace_errors = {"p1": PostizUnclear("no answer")}
    with pytest.raises(BlockedError) as blocked:
        env.run()
    assert blocked.value.choices == [TRY_AGAIN] and "Check Postiz first" in blocked.value.reason
    env.client.calls.clear()
    with pytest.raises(BlockedError):
        env.run()
    assert env.client.calls == []


def test_try_again_after_an_unclear_replace_resumes_the_replace_and_never_posts_again(env):
    queued_then_new_video(env)
    env.client.replace_errors = {"p1": PostizUnclear("no answer")}
    with pytest.raises(BlockedError):
        env.run()
    env.exports.mark_checked(env.card.id)  # what choosing the try again option does
    env.client.replace_errors = {}
    env.client.calls.clear()
    env.run(choice=TRY_AGAIN)
    assert env.client.names == ["group_posts", "upload", "move", "replace_media", "replace_media"]
    assert "enqueue" not in env.client.names
    assert env.exports.for_card(env.card.id).status == "queued"


def test_an_upload_only_record_uploads_the_new_video_and_records_its_media_id(env):
    env.run(mode="upload_only")
    env.client.calls.clear()
    env.video_path.write_bytes(b"a new video")
    env.run(mode="upload_only")
    record = env.exports.for_card(env.card.id)
    assert env.client.names == ["upload", "move"]
    assert (record.status, record.kind, record.media_id) == ("uploaded", "upload", "m1")


def test_an_upload_only_record_stays_upload_only_when_the_mode_is_now_upload_and_queue(env):
    env.run(mode="upload_only")
    env.client.calls.clear()
    env.video_path.write_bytes(b"a new video")
    env.run(mode="upload_and_queue")
    record = env.exports.for_card(env.card.id)
    assert env.client.names == ["upload", "move"]
    assert (record.status, record.kind, record.media_id, record.queue_id) == ("uploaded", "upload", "m1", None)


def test_a_record_from_before_this_feature_is_replaced_through_the_group_lookup(env):
    sent_before_groups_were_saved(env)
    env.client.listed = [found("a1", "g1"), found("a2", "g1", "c2")]
    env.run()
    assert ("replace_media", "p1", "m1") in env.client.calls and ("replace_media", "p2", "m1") in env.client.calls
    assert env.client.calls[:3] == [("posts_between", NOW, ONE_YEAR_LATER), ("group_posts", "g1"), ("upload", str(env.video_path))]


def test_gone_posts_block_the_card_with_the_reason_and_send_nothing(env):
    env.run()
    env.client.calls.clear()
    env.video_path.write_bytes(b"a new video")
    env.client.group_error = PostizPostsGone("Postiz no longer has the posts for this group")
    with pytest.raises(BlockedError) as blocked:
        env.run()
    assert "no longer" in blocked.value.reason
    assert env.client.names == ["group_posts"]


def test_a_too_old_postiz_blocks_the_card_with_postiz_needs_updating_and_try_again(env):
    env.run()
    env.client.calls.clear()
    env.video_path.write_bytes(b"a new video")
    env.client.group_error = PostizNeedsUpdate("This Postiz does not have the group route yet, so it needs updating")
    with pytest.raises(BlockedError) as blocked:
        env.run()
    assert "Postiz needs updating" in blocked.value.reason and blocked.value.choices == [TRY_AGAIN]
    assert env.client.names == ["group_posts"]


ONE_YEAR_LATER = "2027-11-21T10:00:00+00:00"


def found(post_id, group, channel="c1", state="QUEUE", content="Saturday class"):
    """A post the search of the date window finds, with its group and channel."""
    return ListedPost(post_id, content, state, group, channel, FUTURE)


def sent_before_groups_were_saved(env):
    """A queued card whose record has only its queue ID: no group, and no post IDs."""
    env.run()
    record = env.exports.for_card(env.card.id)
    env.exports.update(record.id, post_ids=[], group_id="")
    env.client.calls.clear()
    env.log.clear()
    env.video_path.write_bytes(b"a new video")


def test_a_record_with_no_group_finds_its_group_by_search_and_saves_it(env):
    sent_before_groups_were_saved(env)
    first = env.exports.for_card(env.card.id)
    env.client.listed = [found("a1", "g9"), found("a2", "g9", "c2")]
    env.run()
    assert env.client.calls[:2] == [("posts_between", NOW, ONE_YEAR_LATER), ("group_posts", "g9")]
    assert [call[0] for call in env.client.calls if call[0] == "replace_media"] == ["replace_media", "replace_media"]
    saved = next(record for record in env.exports.list_all() if record.id == first.id)
    assert saved.group_id == "g9"


def test_two_groups_matching_block_the_card_and_send_nothing(env):
    sent_before_groups_were_saved(env)
    env.client.listed = [found("a1", "g9"), found("a2", "g8", "c2")]
    with pytest.raises(BlockedError) as blocked:
        env.run()
    assert "sent before groups were saved" in blocked.value.reason and "by hand" in blocked.value.reason and "Skip" in blocked.value.reason
    assert env.client.names == ["posts_between"]
    assert not env.exports.for_card(env.card.id).group_id


def test_no_group_matching_blocks_the_card_and_sends_nothing(env):
    sent_before_groups_were_saved(env)
    with pytest.raises(BlockedError) as blocked:
        env.run()
    assert "by hand" in blocked.value.reason
    assert env.client.names == ["posts_between"]


def test_a_matching_caption_on_a_channel_outside_the_pipeline_is_ignored(env):
    sent_before_groups_were_saved(env)
    env.client.listed = [found("a1", "g9", "c9"), found("a2", "g8")]
    env.run()
    assert ("group_posts", "g8") in env.client.calls and ("group_posts", "g9") not in env.client.calls


def test_a_published_post_is_ignored(env):
    sent_before_groups_were_saved(env)
    env.client.listed = [found("a1", "g9", state="PUBLISHED"), found("a2", "g8", "c2")]
    env.run()
    assert ("group_posts", "g8") in env.client.calls and ("group_posts", "g9") not in env.client.calls


def test_a_caption_that_differs_is_not_a_match(env):
    sent_before_groups_were_saved(env)
    env.client.listed = [found("a1", "g9", content="Saturday class!")]
    with pytest.raises(BlockedError):
        env.run()
    assert env.client.names == ["posts_between"]


def test_a_failed_search_changes_nothing_and_is_a_stage_error(env):
    sent_before_groups_were_saved(env)
    env.client.list_error = PostizError("Postiz said 500 for /public/v1/posts")
    with pytest.raises(StageError, match="500"):
        env.run()
    assert env.client.names == ["posts_between"]
    assert not env.exports.for_card(env.card.id).group_id


def test_a_record_that_already_has_a_group_does_not_search(env):
    env.run()
    env.client.calls.clear()
    env.video_path.write_bytes(b"a new video")
    env.run()
    assert "posts_between" not in env.client.names and env.client.calls[0] == ("group_posts", "g1")


def gone(env):
    """The card's queued posts are gone from Postiz, and the video has changed."""
    env.run()
    env.client.calls.clear()
    env.log.clear()
    env.video_path.write_bytes(b"a new video")
    env.client.group_error = PostizPostsGone("Postiz no longer has the posts for this group")


def test_gone_posts_offer_post_as_new_and_skip(env):
    gone(env)
    with pytest.raises(BlockedError) as blocked:
        env.run()
    assert blocked.value.choices == [POST_AS_NEW, SKIP]
    assert env.client.names == ["group_posts"]


def test_post_as_new_queues_a_new_item_with_the_current_settings_and_records_it(env):
    gone(env)
    first = env.exports.for_card(env.card.id)
    env.run(choice=POST_AS_NEW, caption="Fresh", postType="draft")
    assert env.client.names == ["group_posts", "upload", "move", "enqueue"]
    _, pipeline, post_type, caption, media, _ = env.client.calls[-1]
    assert (pipeline, post_type, caption, media.id) == ("p1", "draft", "Fresh", "m1")
    record = env.exports.for_card(env.card.id)
    assert record.id != first.id
    assert (record.kind, record.status, record.queue_id, record.sha256) == ("post", "queued", "q1", env.sha())


def test_skip_approves_the_card_and_sends_nothing(env):
    gone(env)
    assert env.run(choice=SKIP) is env.video
    assert env.client.names == ["group_posts"]
    assert env.exports.for_card(env.card.id).status == "queued"
    assert any("Skipped" in line for line in env.log)


def test_a_stale_skip_choice_is_ignored_while_the_posts_are_still_there(env):
    env.run()
    env.client.calls.clear()
    env.video_path.write_bytes(b"a new video")
    env.run(choice=SKIP)
    assert env.client.names == ["group_posts", "upload", "move", "replace_media", "replace_media"]


def test_a_legacy_record_the_search_cannot_find_offers_post_as_new_and_skip(env):
    sent_before_groups_were_saved(env)
    with pytest.raises(BlockedError) as blocked:
        env.run()
    assert blocked.value.choices == [POST_AS_NEW, SKIP]
    assert env.client.names == ["posts_between"]


def test_the_queued_baseline_skips_a_newer_upload_only_record(env):
    env.run()
    queued = env.exports.for_card(env.card.id)
    newer = env.exports.start(env.card.id, "other", "Saturday class")
    env.exports.update(newer, status="uploaded")
    assert env.exports.for_card(env.card.id).id == newer
    assert env.exports.for_card(env.card.id, queued=True).id == queued.id


def test_part_and_parts_tags_render_the_part_number_and_the_total():
    labels = {**LABELS, "part": "2", "parts": "3"}
    assert render_caption("PART {{part}} of the video! ({{part}}/{{parts}})", labels) == "PART 2 of the video! (2/3)"


def test_part_and_parts_are_built_in_names_a_folder_pattern_cannot_reuse():
    with pytest.raises(ValueError, match="built in"):
        STAGE.settings_model(source_pattern=r"(?P<part>\d+)$")
