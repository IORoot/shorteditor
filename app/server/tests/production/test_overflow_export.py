import pytest

from collector_server.production.stage_api import BlockedError
from collector_server.production.stages.postiz_export import STAGE
from tests.production.test_postiz_export import INSTAGRAM, YOUTUBE, Env

MAIN = {"pipelineId": "main-pipe", "channels": [INSTAGRAM], "caption": "Main {{name}}", "approval": "auto", "postType": "schedule"}
OVERFLOW = {
    "overflowPipelineId": "overflow-pipe",
    "overflowChannels": [YOUTUBE],
    "overflowCaption": "Part caption {{name}}",
    "overflowApproval": "auto",
    "overflowPostType": "draft",
}


@pytest.fixture
def env(db, tmp_path):
    return Env(db, tmp_path)


def post_as_part(env, part_number, card=None, **settings):
    """Runs the post stage for a card that is part N of a split (None for an unsplit clip)."""
    ctx = env.ctx(card)
    ctx.part_number = part_number
    values = {"folderId": "f1", **MAIN, **settings}
    return STAGE.run(env.video, STAGE.settings_model(**values), ctx)


def enqueued(env):
    return [call for call in env.client.calls if call[0] == "enqueue"]


def test_part_one_posts_with_the_main_section(env):
    post_as_part(env, 1, **OVERFLOW)
    [(_, pipeline, post_type, caption, _, channels)] = enqueued(env)
    assert (pipeline, post_type, caption) == ("main-pipe", "schedule", "Main Saturday class")
    assert [channel[0] for channel in channels] == ["c1"]


def test_a_part_after_the_first_posts_with_the_overflow_section(env):
    post_as_part(env, 2, **OVERFLOW)
    [(_, pipeline, post_type, caption, _, channels)] = enqueued(env)
    assert (pipeline, post_type, caption) == ("overflow-pipe", "draft", "Part caption Saturday class")
    assert [channel[0] for channel in channels] == ["c2"]


def test_a_part_with_no_overflow_pipeline_blocks_naming_the_pipeline_and_sends_nothing(env):
    with pytest.raises(BlockedError) as blocked:
        post_as_part(env, 3, **{**OVERFLOW, "overflowPipelineId": None})
    assert "overflow pipeline" in blocked.value.reason.lower()
    assert "Overflow pipeline" in blocked.value.reason
    assert blocked.value.choices == []
    assert env.client.calls == []
    assert env.exports.for_card(env.card.id) is None


def test_an_unsplit_clip_ignores_the_overflow_section(env):
    post_as_part(env, None, **{**OVERFLOW, "overflowPipelineId": None})
    [(_, pipeline, post_type, caption, _, _)] = enqueued(env)
    assert (pipeline, post_type, caption) == ("main-pipe", "schedule", "Main Saturday class")


def test_an_unsplit_clip_with_no_overflow_section_posts_as_before(env):
    post_as_part(env, None)
    [(_, pipeline, *_)] = enqueued(env)
    assert pipeline == "main-pipe"


def test_approval_on_one_part_card_does_not_hold_or_release_another(env):
    second = env.other
    third = env.passes.create(env.card.batch_id, "2026-11-21T10:00:00+00:00", folder=str(env.tmp_path / "third"))
    settings = STAGE.settings_model(**{**MAIN, **OVERFLOW, "overflowApproval": "manual"})
    held_second = STAGE.holds_for_approval(STAGE.settings_for_part(settings, 2))
    held_third = STAGE.holds_for_approval(STAGE.settings_for_part(settings, 3))
    assert (held_second, held_third) == (True, True)

    post_as_part(env, 2, card=second, **{**OVERFLOW, "overflowApproval": "manual"})  # part 2 runs (its approval was given)
    assert len(enqueued(env)) == 1
    assert env.exports.for_card(second.id) is not None
    assert env.exports.for_card(third.id) is None  # the other part card is untouched
    assert STAGE.holds_for_approval(STAGE.settings_for_part(settings, 3)) is True


def test_the_main_approval_does_not_hold_a_part_card_on_the_overflow_approval(env):
    settings = STAGE.settings_model(**{**MAIN, **OVERFLOW, "approval": "manual", "overflowApproval": "auto"})
    assert STAGE.holds_for_approval(STAGE.settings_for_part(settings, 2)) is False
    assert STAGE.holds_for_approval(STAGE.settings_for_part(settings, 1)) is True


def test_the_overflow_section_has_no_delay_setting():
    fields = STAGE.settings_model.model_fields
    assert not any("delay" in name or "offset" in name for name in fields)
