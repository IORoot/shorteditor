import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.picture_cache import PictureCache
from collector_server.production.service import ProductionService
from collector_server.production.stage_api import StageStep
from tests.production.helpers import FakePipelines, make_clip, requires_ffmpeg
from tests.production.test_runner import JOIN, NOW, SMALL, Env

LIMIT = JOIN.index("limit_length")
SPLIT_IN_FOUR = {**SMALL, "limit_length": {"maxSeconds": 4, "choice": "split", "minRemainderSeconds": 0}}


@pytest.fixture
def env(db, tmp_path):
    return Env(db, tmp_path)


@pytest.fixture
def service(db, env):
    return ProductionService(env.batches, env.passes, env.logs, StageLibrary(build_registry()), FakePipelines(), lambda: NOW,
                             str(env.root / "out"), ["local"], pictures=PictureCache(str(env.root / "cache")))


def three_clips(env, seconds=3):
    """Nine seconds of footage in three clips: split at 4 seconds, it makes parts of 4, 4 and 1."""
    for name in ("a", "b", "c"):
        make_clip(env.inbox / f"{name}.mp4", seconds=seconds)


def cut_length(card):
    """The length of the cut list this card's limit-length stage left: its own part once it has been split."""
    row = next(row for row in card.stages if row.key == "limit_length")
    return round(row.output.total, 1)


@requires_ffmpeg
def test_a_split_makes_a_card_for_each_later_part_in_order(env):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT_IN_FOUR))
    parts = env.passes.children(first.id)
    assert first.status == "review" and (first.part_number, first.part_count) == (1, 3)
    assert [(p.part_number, p.part_count, p.split_of) for p in parts] == [(2, 3, first.id), (3, 3, first.id)]
    assert all(p.folder == first.folder for p in parts)


@requires_ffmpeg
def test_each_part_card_has_its_own_cut_list_and_renders_it(env):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT_IN_FOUR))
    second, third = [env.run(p) for p in env.passes.children(first.id)]
    assert (second.status, third.status) == ("review", "review")
    assert [cut_length(card) for card in (first, second, third)] == [4.0, 4.0, 1.0]
    assert abs(second.output.duration - 4.0) < 0.4 and abs(third.output.duration - 1.0) < 0.4


@requires_ffmpeg
def test_a_part_card_starts_after_the_limit_stage_and_does_not_scan_again(env):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT_IN_FOUR))
    second = env.run(env.passes.children(first.id)[0])
    log = env.logs.for_pass(second.id, "pipeline")
    assert "Running again from Apply my trims" in log  # the trims step is added after the limit stage, so every part gets it
    assert not any(line.startswith("Scan folder started") for line in log)
    assert not any(line.startswith("Limit length started") for line in log)


@requires_ffmpeg
def test_a_split_is_labelled_and_linked_on_every_card(env, service):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT_IN_FOUR))
    cards = {card.pass_id: card for card in service.cards()}
    assert (cards[first.id].part_number, cards[first.id].part_count, cards[first.id].split_of) == (1, 3, None)
    for part in env.passes.children(first.id):
        assert (cards[part.id].part_number, cards[part.id].part_count, cards[part.id].split_of) == (part.part_number, 3, first.id)
        assert cards[part.id].split_of_pass_number == first.number
    assert cards[first.id].split_of_pass_number is None


@requires_ffmpeg
def test_a_video_under_the_limit_is_one_card_with_no_label(env, service):
    three_clips(env)
    single = env.run(env.queue(settings={**SMALL, "limit_length": {"maxSeconds": 600, "choice": "split", "minRemainderSeconds": 0}}))
    assert single.status == "review" and env.passes.children(single.id) == []
    [card] = [card for card in service.cards() if card.pass_id == single.id]
    assert (card.part_number, card.part_count, card.split_of) == (None, None, None)


@requires_ffmpeg
def test_rerunning_the_limit_stage_replaces_the_part_cards_instead_of_duplicating_them(env, service):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT_IN_FOUR))
    before = {p.part_number: p.id for p in env.passes.children(first.id)}
    service.save_stage_settings(first.id, "limit_length", {"maxSeconds": 2, "minRemainderSeconds": 0})
    first = env.run(service.rerun_from(first.id, LIMIT))
    after = {p.part_number: p.id for p in env.passes.children(first.id)}
    assert first.part_count == 5 and sorted(after) == [2, 3, 4, 5]
    assert all(after[number] == before[number] for number in before)  # the cards that were there are updated, not replaced
    assert len(env.passes.for_run(first.run_id)) == 5  # one card for each part, and no more
    assert cut_length(first) == 2.0


@requires_ffmpeg
def test_rerunning_with_a_limit_that_no_longer_splits_removes_the_part_cards(env, service):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT_IN_FOUR))
    assert len(env.passes.children(first.id)) == 2
    service.save_stage_settings(first.id, "limit_length", {"maxSeconds": 600})
    first = env.run(service.rerun_from(first.id, LIMIT))
    assert first.status == "review" and first.part_count is None
    assert env.passes.children(first.id) == []
    assert len(env.passes.for_run(first.run_id)) == 1


@requires_ffmpeg
def test_a_part_card_rerun_that_no_longer_splits_keeps_its_part_label_and_link(env, service):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT_IN_FOUR))
    second = env.run(env.passes.children(first.id)[0])
    service.save_stage_settings(second.id, "limit_length", {"maxSeconds": 600})
    second = env.run(service.rerun_from(second.id, LIMIT))
    assert second.status == "review"
    assert (second.part_number, second.part_count, second.split_of) == (2, 3, first.id)
    [card] = [card for card in service.cards() if card.pass_id == second.id]
    assert (card.part_number, card.part_count, card.split_of, card.split_of_pass_number) == (2, 3, first.id, first.number)


@requires_ffmpeg
def test_deleting_a_part_card_clears_the_label_on_the_first_card_and_keeps_the_other_parts_labelled(env, service):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT_IN_FOUR))
    second, third = env.passes.children(first.id)
    service.card_action(second.id, "delete")
    assert env.passes.get(second.id) is None
    assert (env.passes.get(first.id).part_number, env.passes.get(first.id).part_count) == (None, None)
    assert (env.passes.get(third.id).part_number, env.passes.get(third.id).part_count, env.passes.get(third.id).split_of) == (3, 3, first.id)


@requires_ffmpeg
def test_a_part_card_that_would_split_again_fails_and_points_to_the_first_card(env, service):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT_IN_FOUR))
    second = env.run(env.passes.children(first.id)[0])
    service.save_stage_settings(second.id, "limit_length", {"maxSeconds": 2})
    failed = env.run(service.rerun_from(second.id, LIMIT))
    assert failed.status == "failed" and "Run the first card of the split" in failed.error
    assert env.passes.children(second.id) == []


@requires_ffmpeg
def test_deleting_the_first_card_deletes_its_part_cards(env, service):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT_IN_FOUR))
    part_ids = [p.id for p in env.passes.children(first.id)]
    service.card_action(first.id, "delete")
    assert env.passes.get(first.id) is None and all(env.passes.get(pid) is None for pid in part_ids)


@requires_ffmpeg
def test_part_cards_wait_as_held_when_the_batch_does_not_run_by_itself(env):
    three_clips(env)
    steps = [StageStep(key=k, settings=SPLIT_IN_FOUR.get(k, {})) for k in JOIN]
    batch = env.batches.create("Coach Saturdays", str(env.inbox), None, steps, "any", str(env.root / "out"), NOW, auto_run=False)
    card = env.passes.create(batch.id, NOW, run_id=None, folder=str(env.inbox))
    first = env.run(card)
    assert first.status == "review"
    assert [p.status for p in env.passes.children(first.id)] == ["held", "held"]
