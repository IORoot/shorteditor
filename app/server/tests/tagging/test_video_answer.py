import json
import time

from collector_server.tagging.model_answer import VIDEO_PROMPT, KnownNames, ParsedAnswer, build_video_messages, parse_frames_reply

N = 6


def known(offered=("balance", "rail", "vault"), *, hidden=(), aliases=None, rejected=()):
    return KnownNames(offered=frozenset(offered), primaries=frozenset(offered) | frozenset(hidden), aliases=dict(aliases or {}), rejected=frozenset(rejected))


def frame(number, tags=(), proposals=()):
    return {"frame": number, "tags": list(tags), "proposals": list(proposals)}


def reply(*frames):
    return json.dumps({"frames": list(frames)})


def read(text, names=None, count=N) -> ParsedAnswer:
    parsed = parse_frames_reply(text, names or known(), count)
    assert parsed is not None
    return parsed


def shares(parsed):
    return [(t.name, t.confidence) for t in parsed.tags]


def proposal(name, suggested=None):
    return {"name": name, "suggestedPrimary": suggested}


def test_a_tag_is_as_confident_as_the_share_of_frames_that_show_it():
    text = reply(*[frame(i, ["balance"]) for i in (1, 2, 3, 4)], frame(5, ["rail"]), frame(6))
    assert shares(read(text)) == [("balance", 4 / 6), ("rail", 1 / 6)]


def test_a_tag_repeated_within_one_frame_counts_once():
    text = reply(frame(1, ["balance", "balance", "Balance"]), frame(2))
    assert shares(read(text, count=2)) == [("balance", 0.5)]


def test_tags_come_best_first_then_by_name():
    text = reply(frame(1, ["vault", "rail"]), frame(2, ["rail"]))
    assert shares(read(text, count=2)) == [("rail", 1.0), ("vault", 0.5)]


def test_a_fenced_answer_is_read():
    text = 'Here:\n```json\n' + reply(frame(1, ["rail"])) + '\n```\nDone'
    assert shares(read(text, count=1)) == [("rail", 1.0)]


def test_an_answer_surrounded_by_chatter_is_read_and_the_last_useful_one_wins():
    text = "Format: " + reply(frame(1, ["rail"])) + " and my answer: " + reply(frame(1, ["vault"]))
    assert shares(read(text, count=1)) == [("vault", 1.0)]


def test_a_final_empty_example_does_not_hide_the_real_answer():
    text = reply(frame(1, ["vault"])) + " for example " + reply(frame(1, ["nothing-offered"]))
    assert shares(read(text, count=1)) == [("vault", 1.0)]


def test_a_well_formed_answer_with_nothing_in_it_is_readable_and_empty():
    assert read(reply(frame(1), frame(2)), count=2) == ParsedAnswer([], [])
    assert read('{"frames": []}', count=2) == ParsedAnswer([], [])


def test_answers_with_no_frames_structure_are_unreadable():
    for text in ("I cannot tell.", "", '{"tags": [{"name": "rail", "confidence": 0.9}]}', '{"frames": "none"}', '{"frames": [1, 2]}', '["rail"]', '{"colour": "red"}'):
        assert parse_frames_reply(text, known(), N) is None, text


def test_a_bare_list_of_frame_objects_is_read():
    assert shares(read(json.dumps([frame(1, ["rail"]), frame(2, ["rail"])]), count=2)) == [("rail", 1.0)]


def test_tags_may_be_names_or_objects_with_a_name():
    text = reply(frame(1, [{"name": "rail", "confidence": 0.9}, "vault"]), frame(2, [{"name": "rail"}]))
    assert shares(read(text, count=2)) == [("rail", 1.0), ("vault", 0.5)]


def test_names_that_are_not_offered_are_dropped_and_names_are_in_normal_form():
    text = reply(frame(1, ["parkour", " RAIL ", "hidden", "apple-dog"]))
    assert shares(read(text, known(hidden=["hidden"]), count=1)) == [("rail", 1.0)]


def test_an_alias_is_rewritten_to_its_offered_tag_and_not_double_counted():
    names = known(aliases={"bar": "rail", "secret-alias": "hidden"}, hidden=["hidden"])
    text = reply(frame(1, ["bar", "rail"]), frame(2, ["bar"]), frame(3, ["secret-alias"]))
    assert shares(read(text, names, count=4)) == [("rail", 0.5)]


def test_frame_numbers_outside_the_range_are_ignored_and_missing_frames_still_count():
    text = reply(frame(0, ["rail"]), frame(1, ["rail"]), frame(7, ["rail"]), frame(-3, ["rail"]), frame(99, ["vault"]))
    assert shares(read(text, count=4)) == [("rail", 0.25)]


def test_a_list_longer_or_shorter_than_the_frames_is_tolerated():
    assert shares(read(reply(frame(1, ["rail"]), frame(2, ["rail"])), count=6)) == [("rail", 2 / 6)]
    assert shares(read(reply(*[frame(i, ["rail"]) for i in range(1, 10)]), count=3)) == [("rail", 1.0)]


def test_duplicate_frame_numbers_are_merged():
    text = reply(frame(1, ["rail"]), frame(1, ["rail", "vault"]), frame(2))
    assert shares(read(text, count=2)) == [("rail", 0.5), ("vault", 0.5)]


def test_frame_numbers_may_be_written_as_text_or_whole_numbers_with_a_point():
    text = json.dumps({"frames": [{"frame": "1", "tags": ["rail"]}, {"frame": 2.0, "tags": ["rail"]}, {"frame": 2.5, "tags": ["rail"]}, {"frame": True, "tags": ["rail"]}, {"tags": ["rail"]}]})
    assert shares(read(text, count=4)) == [("rail", 0.5)]


def test_frame_numbers_that_are_huge_or_not_finite_are_ignored_without_failing():
    bad_numbers = ["9" * 5000, "1e999", " " + "1" * 7, float("inf"), float("-inf"), float("nan"), 10**30, 1e300, "-1"]
    for number in bad_numbers:
        text = json.dumps({"frames": [{"frame": number, "tags": ["vault"]}, {"frame": 1, "tags": ["rail"]}]})
        assert shares(read(text, count=2)) == [("rail", 0.5)], repr(number)[:30]


def test_a_frame_with_a_missing_or_wrong_tags_field_shows_nothing():
    text = json.dumps({"frames": [{"frame": 1}, {"frame": 2, "tags": "rail"}, {"frame": 3, "tags": [5, None, ["rail"]]}, {"frame": 4, "tags": ["rail"]}]})
    assert shares(read(text, count=4)) == [("rail", 0.25)]


def test_proposals_get_the_share_of_frames_that_proposed_them():
    text = reply(frame(1, proposals=[proposal("ledge", "rail")]), frame(2, proposals=[proposal("ledge")]), frame(3), frame(4))
    parsed = read(text, count=4)
    assert [(p.name, p.confidence, p.suggested_primary) for p in parsed.proposals] == [("ledge", 0.5, "rail")]


def test_a_proposal_that_is_an_offered_tag_or_alias_counts_as_that_tag():
    names = known(aliases={"bar": "rail"})
    text = reply(frame(1, proposals=[proposal("vault"), proposal("bar")]), frame(2, ["rail"]))
    parsed = read(text, names, count=2)
    assert shares(parsed) == [("rail", 1.0), ("vault", 0.5)]
    assert parsed.proposals == []


def test_proposal_hygiene_drops_bad_rejected_and_hidden_names_and_non_offered_primaries():
    names = known(hidden=["hidden"], rejected=["nope"])
    text = reply(frame(1, proposals=[proposal("apple-thing"), proposal("not valid!!"), proposal("nope"), proposal("hidden"), proposal("ledge", "hidden"), proposal("curb", "Rail")]))
    parsed = read(text, names, count=1)
    assert [(p.name, p.suggested_primary) for p in parsed.proposals] == [("curb", "rail"), ("ledge", None)]


def test_at_most_three_proposals_are_read_from_a_frame_and_kept_overall():
    text = reply(frame(1, proposals=[proposal(f"idea-{i}") for i in range(8)]))
    assert [p.name for p in read(text, count=1).proposals] == ["idea-0", "idea-1", "idea-2"]
    several = reply(*[frame(i, proposals=[proposal(f"idea-{i}")]) for i in range(1, 6)])
    assert len(read(several, count=5).proposals) == 3


def test_proposals_with_no_name_are_skipped_without_breaking_the_frame():
    text = reply(frame(1, ["rail"], proposals=[{"suggestedPrimary": "rail"}, "ledge", proposal("curb")]))
    parsed = read(text, count=1)
    assert shares(parsed) == [("rail", 1.0)] and [p.name for p in parsed.proposals] == ["curb"]


def test_hostile_replies_are_unreadable_and_quick():
    for text in ("[" * 100_000, "{" * 100_000, '{"frames": [' * 20_000, "[{" * 50_000):
        started = time.monotonic()
        assert parse_frames_reply(text, known(), N) is None
        assert time.monotonic() - started < 5


def test_a_huge_frame_list_is_bounded():
    text = reply(*[frame(1, ["rail"] * 3) for _ in range(1_500)])
    assert len(text) < 200_000
    started = time.monotonic()
    assert shares(read(text, count=N)) == [("rail", 1 / 6)]
    late = reply(*[frame(1) for _ in range(150)], frame(2, ["rail"]))  # entries past the first hundred are not read
    assert read(late, count=N).tags == []
    assert time.monotonic() - started < 5


def test_the_video_message_has_every_frame_in_order_after_the_prompt_and_offers_only_the_given_names():
    messages = build_video_messages(["balance", "rail"], ["data:image/jpeg;base64,AAAA", "data:image/jpeg;base64,BBBB", "data:image/jpeg;base64,CCCC"])
    content = messages[0]["content"]
    assert len(messages) == 1 and content[0]["type"] == "text"
    assert [part["image_url"]["url"] for part in content[1:]] == [f"data:image/jpeg;base64,{x}" for x in ("AAAA", "BBBB", "CCCC")]
    assert all(part["type"] == "image_url" for part in content[1:])
    text = content[0]["text"]
    assert "- balance" in text and "- rail" in text
    assert "3 frames" in text and "time order" in text
    assert '"frames"' in text and "suggestedPrimary" in text and "rare" in text
    assert "{FRAMES}" not in text and "{TAGS}" not in text
    assert "{FRAMES}" in VIDEO_PROMPT
