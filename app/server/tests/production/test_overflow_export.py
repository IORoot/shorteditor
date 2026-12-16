from dataclasses import replace
from datetime import datetime, timezone

import pytest

from collector_server.production.stage_api import BlockedError
from collector_server.production.stages.postiz_export import STAGE
from tests.production.test_postiz_export import INSTAGRAM, INSTAGRAM_POST, NOW, Env

MAIN = {"pipelineId": "main-pipe", "channels": [INSTAGRAM], "caption": "Main {{name}}", "approval": "auto", "postType": "schedule"}
OVERFLOW = {"overflowCaption": "Part caption {{name}}", "overflowApproval": "auto"}
PART_ONE_TIME = "2030-01-01T10:00:00Z"
PART_TWO_TIME = datetime(2030, 1, 1, 10, 2, tzinfo=timezone.utc)  # part 1's time plus the default 2 minutes


@pytest.fixture
def env(db, tmp_path):
    return Env(db, tmp_path)


def post_as_part(env, part_number, card=None, first=None, **settings):
    """Runs the post stage for a card that is part N of a split. first is the split's first card, which is part 1."""
    ctx = env.ctx(card)
    ctx.part_number = part_number
    ctx.first_card_id = (first or env.card).id
    values = {"folderId": "f1", **MAIN, **settings}
    return STAGE.run(env.video, STAGE.settings_model(**values), ctx)


def calls(env, name):
    return [call for call in env.client.calls if call[0] == name]


def queue_part_one(env, post_type="schedule", publish=PART_ONE_TIME):
    """Part 1 as the export left it: queued on the main pipeline, with its time in Postiz."""
    env.client.posts = [replace(INSTAGRAM_POST, publish_date=publish)]
    record = env.exports.start(env.card.id, "part-one-sha", "Main Saturday class")
    env.exports.update(record, status="queued", kind="post", post_type=post_type, group_id="g1", queue_id="q1",
                       pipeline_id="main-pipe", media_id="m1", post_ids=[{"id": "p1", "integration": "c1"}])
    return record


def test_part_one_still_queues_on_the_main_pipeline(env):
    post_as_part(env, 1, **OVERFLOW)
    [(_, pipeline, post_type, caption, _, channels)] = calls(env, "enqueue")
    assert (pipeline, post_type, caption) == ("main-pipe", "schedule", "Main Saturday class")
    assert [channel[0] for channel in channels] == ["c1"]
    assert calls(env, "schedule") == []


def test_part_two_goes_on_the_calendar_two_minutes_after_part_one_and_not_a_pipeline(env):
    queue_part_one(env)
    post_as_part(env, 2, card=env.other, **OVERFLOW)
    assert calls(env, "enqueue") == []
    [(_, post_type, when, caption, _, channels)] = calls(env, "schedule")
    assert (post_type, when, caption) == ("schedule", PART_TWO_TIME, "Part caption Saturday class")
    assert [channel[0] for channel in channels] == ["c1"]


def test_part_two_is_recorded_as_a_queued_post_with_its_own_group(env):
    queue_part_one(env)
    post_as_part(env, 2, card=env.other, **OVERFLOW)
    record = env.exports.for_card(env.other.id)
    assert (record.status, record.group_id, record.kind) == ("queued", "g2", "post")


def test_part_two_follows_a_draft_part_one(env):
    queue_part_one(env, post_type="draft")
    post_as_part(env, 2, card=env.other, **OVERFLOW)
    [(_, post_type, *_)] = calls(env, "schedule")
    assert post_type == "draft"


def test_the_gap_after_part_one_is_a_setting(env):
    queue_part_one(env)
    post_as_part(env, 2, card=env.other, **OVERFLOW, partGapMinutes=5)
    [(_, _, when, *_)] = calls(env, "schedule")
    assert when == datetime(2030, 1, 1, 10, 5, tzinfo=timezone.utc)


def test_part_two_blocks_when_part_one_slot_has_passed_and_never_posts_now(env):
    queue_part_one(env, publish="2020-01-01T10:00:00Z")
    with pytest.raises(BlockedError) as blocked:
        post_as_part(env, 2, card=env.other, **OVERFLOW)
    assert "has passed" in blocked.value.reason
    assert not any(name in ("schedule", "enqueue", "upload") for name in [call[0] for call in env.client.calls])


def test_part_two_is_a_draft_when_part_one_has_no_scheduled_time_yet(env):
    queue_part_one(env)
    env.client.posts = [replace(INSTAGRAM_POST, state="DRAFT", publish_date="2026-12-16T16:20:09.684Z")]
    post_as_part(env, 2, card=env.other, **OVERFLOW)
    [(_, post_type, _, _, _, _)] = calls(env, "schedule")
    assert post_type == "draft"
    assert any("saved as a draft" in line for line in env.log)


def test_part_two_blocks_when_part_one_was_not_queued_and_sends_nothing(env):
    with pytest.raises(BlockedError) as blocked:
        post_as_part(env, 2, card=env.other, **OVERFLOW)
    assert "Part 1 was not queued" in blocked.value.reason
    assert env.client.calls == []
    assert env.exports.for_card(env.other.id) is None


def test_part_two_blocks_when_part_one_was_upload_only(env):
    record = env.exports.start(env.card.id, "part-one-sha", "Main Saturday class")
    env.exports.update(record, status="uploaded", kind="upload")
    with pytest.raises(BlockedError):
        post_as_part(env, 2, card=env.other, **OVERFLOW)
    assert env.client.calls == []


def test_part_two_uses_the_part_two_caption_and_approval(env):
    settings = STAGE.settings_model(**{**MAIN, **OVERFLOW, "approval": "manual", "overflowApproval": "auto"})
    assert STAGE.holds_for_approval(STAGE.settings_for_part(settings, 2)) is False
    assert STAGE.holds_for_approval(STAGE.settings_for_part(settings, 1)) is True


def test_an_unsplit_clip_posts_as_before(env):
    post_as_part(env, None, **OVERFLOW)
    [(_, pipeline, post_type, caption, _, _)] = calls(env, "enqueue")
    assert (pipeline, post_type, caption) == ("main-pipe", "schedule", "Main Saturday class")


def test_the_overflow_pipeline_setting_is_gone():
    fields = STAGE.settings_model.model_fields
    assert not any(name.startswith("overflow_pipeline") or name.startswith("overflow_channels") or name == "overflow_post_type" for name in fields)
    assert "part_gap_minutes" in fields


def test_approval_on_one_part_card_does_not_hold_or_release_another(env):
    second = env.other
    third = env.passes.create(env.card.batch_id, NOW, folder=str(env.tmp_path / "third"))
    settings = STAGE.settings_model(**{**MAIN, **OVERFLOW, "overflowApproval": "manual"})
    assert STAGE.holds_for_approval(STAGE.settings_for_part(settings, 2)) is True
    assert STAGE.holds_for_approval(STAGE.settings_for_part(settings, 3)) is True

    queue_part_one(env)
    post_as_part(env, 2, card=second, **{**OVERFLOW, "overflowApproval": "manual"})  # part 2 runs (its approval was given)
    assert len(calls(env, "schedule")) == 1
    assert env.exports.for_card(second.id) is not None
    assert env.exports.for_card(third.id) is None  # the other part card is untouched
    assert STAGE.holds_for_approval(STAGE.settings_for_part(settings, 3)) is True


def projected(publish, state="DRAFT"):
    return replace(INSTAGRAM_POST, state=state, publish_date=publish, slot_source="projected")


def test_part_two_follows_a_projected_slot_for_a_pipeline_draft(env):
    queue_part_one(env)
    env.client.posts = [projected("2026-12-21T12:00:00.000Z")]
    post_as_part(env, 2, card=env.other, **OVERFLOW)
    [(_, post_type, when, *_)] = calls(env, "schedule")
    assert (post_type, when) == ("schedule", datetime(2026, 12, 21, 12, 2, tzinfo=timezone.utc))


def test_part_three_is_two_minutes_after_part_two(env):
    queue_part_one(env)
    env.client.posts = [projected("2026-12-21T12:00:00.000Z")]
    third = env.passes.create(env.card.batch_id, NOW, folder=str(env.tmp_path / "third"))
    post_as_part(env, 3, card=third, first=env.card, **OVERFLOW)
    [(_, _, when, *_)] = calls(env, "schedule")
    assert when == datetime(2026, 12, 21, 12, 4, tzinfo=timezone.utc)
