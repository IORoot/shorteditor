import time

import pytest

from collector_server.tagging.model_answer import IMAGE_PROMPT, ChosenTag, KnownNames, ProposedTag, build_messages, parse_answer, parse_reply

OFFERED = {"balance", "rail", "vault"}


def names(chosen):
    return [(c.name, c.confidence) for c in chosen]


def test_clean_json_is_read():
    assert names(parse_answer('[{"name": "balance", "confidence": 0.9}, {"name": "rail", "confidence": 0.4}]', OFFERED)) == [("balance", 0.9), ("rail", 0.4)]


def test_json_in_a_code_fence_is_read():
    text = 'Here you go:\n```json\n[{"name": "rail", "confidence": 0.7}]\n```\nHope that helps'
    assert names(parse_answer(text, OFFERED)) == [("rail", 0.7)]


def test_json_surrounded_by_extra_text_is_read():
    assert names(parse_answer('I think [{"name": "vault", "confidence": 0.5}] fits best.', OFFERED)) == [("vault", 0.5)]


def test_an_object_holding_the_list_is_read():
    assert names(parse_answer('{"tags": [{"name": "vault", "confidence": 0.5}]}', OFFERED)) == [("vault", 0.5)]


def test_an_answer_with_no_json_or_the_wrong_shape_cannot_be_read():
    assert parse_answer("I cannot tell.", OFFERED) is None
    assert parse_answer('{"colour": "red"}', OFFERED) is None
    assert parse_answer('["balance"]', OFFERED) is None
    assert parse_answer("", OFFERED) is None


def test_an_empty_list_is_a_readable_answer_with_no_tags():
    assert parse_answer("[]", OFFERED) == []


def test_names_that_were_not_offered_are_ignored():
    assert names(parse_answer('[{"name": "parkour", "confidence": 0.9}, {"name": "rail", "confidence": 0.3}]', OFFERED)) == [("rail", 0.3)]


def test_names_are_compared_in_normal_form():
    assert names(parse_answer('[{"name": " Rail ", "confidence": 0.3}]', OFFERED)) == [("rail", 0.3)]
    assert names(parse_answer('[{"name": "Balance Beam", "confidence": 0.3}]', {"balance-beam"})) == [("balance-beam", 0.3)]


def test_a_repeated_name_keeps_its_highest_confidence():
    text = '[{"name": "rail", "confidence": 0.2}, {"name": "rail", "confidence": 0.8}]'
    assert names(parse_answer(text, OFFERED)) == [("rail", 0.8)]


def test_confidence_out_of_range_is_held_to_zero_and_one():
    chosen = parse_answer('[{"name": "rail", "confidence": 1.7}, {"name": "vault", "confidence": -2}]', OFFERED)
    assert names(chosen) == [("rail", 1.0), ("vault", 0.0)]


def test_a_confidence_written_as_a_string_is_read_and_one_that_is_not_a_number_is_skipped():
    text = '[{"name": "rail", "confidence": "0.6"}, {"name": "vault", "confidence": "high"}, {"name": "balance"}, {"name": "balance", "confidence": true}]'
    assert names(parse_answer(text, OFFERED)) == [("rail", 0.6)]


def test_the_best_tags_come_first():
    text = '[{"name": "rail", "confidence": 0.2}, {"name": "vault", "confidence": 0.9}, {"name": "balance", "confidence": 0.5}]'
    assert [c.name for c in parse_answer(text, OFFERED)] == ["vault", "balance", "rail"]


def test_the_message_offers_exactly_the_given_names_and_carries_the_image():
    messages = build_messages(["balance", "rail"], "data:image/jpeg;base64,AAAA")
    text = messages[0]["content"][0]["text"]
    assert "- balance" in text and "- rail" in text
    assert messages[0]["content"][1] == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}
    assert isinstance(ChosenTag("a", 0.5), ChosenTag)


def test_an_example_followed_by_the_real_answer_gives_the_real_answer():
    text = 'Example: [{"name": "balance", "confidence": 0.9}] Actual: [{"name": "vault", "confidence": 0.8}]'
    assert names(parse_answer(text, {"vault"})) == [("vault", 0.8)]


def test_the_last_list_with_an_offered_tag_wins_when_several_do():
    text = '[{"name": "rail", "confidence": 0.9}] then [{"name": "vault", "confidence": 0.8}]'
    assert names(parse_answer(text, OFFERED)) == [("vault", 0.8)]


def test_a_real_answer_followed_by_an_example_with_no_offered_tag_keeps_the_real_answer():
    text = '[{"name": "vault", "confidence": 0.8}] and, for the format, [{"name": "dog", "confidence": 0.9}]'
    assert names(parse_answer(text, OFFERED)) == [("vault", 0.8)]


def test_a_fenced_block_after_unfenced_chatter_with_a_list_is_preferred():
    text = 'I saw [{"name": "rail", "confidence": 0.9}] maybe.\n```json\n[{"name": "vault", "confidence": 0.6}]\n```'
    assert names(parse_answer(text, OFFERED)) == [("vault", 0.6)]


def test_the_last_of_two_fenced_blocks_is_preferred():
    text = '```json\n[{"name": "rail", "confidence": 0.9}]\n```\nBetter:\n```json\n[{"name": "vault", "confidence": 0.6}]\n```'
    assert names(parse_answer(text, OFFERED)) == [("vault", 0.6)]


def test_an_unfenced_answer_with_tags_beats_a_fenced_one_with_none():
    text = '```json\n[]\n```\n[{"name": "vault", "confidence": 0.6}]'
    assert names(parse_answer(text, OFFERED)) == [("vault", 0.6)]


def test_well_formed_answers_with_no_offered_tag_are_a_readable_empty_answer():
    assert parse_answer('[{"name": "dog", "confidence": 0.9}] [{"name": "cat", "confidence": 0.9}]', OFFERED) == []


def test_a_reply_of_a_hundred_thousand_brackets_is_unreadable_and_quick():
    for text in ("[" * 100_000, "{" * 100_000, "[{" * 50_000, "[1," * 40_000):
        started = time.monotonic()
        assert parse_answer(text, OFFERED) is None
        assert time.monotonic() - started < 5


# --- proposed tags ---


def known(offered=("balance", "rail", "vault"), *, hidden=(), aliases=None, rejected=()):
    return KnownNames(offered=frozenset(offered), primaries=frozenset(offered) | frozenset(hidden), aliases=dict(aliases or {}), rejected=frozenset(rejected))


def reply(tags=(), proposals=()):
    import json

    return json.dumps({"tags": [{"name": n, "confidence": c} for n, c in tags], "proposals": proposals})


def proposal(name, confidence=0.7, suggested="balance"):
    return {"name": name, "confidence": confidence, "suggestedPrimary": suggested}


def read(text, names=None):
    parsed = parse_reply(text, names or known())
    assert parsed is not None
    return parsed


def test_the_prompt_asks_for_tags_and_proposals():
    assert "proposals" in IMAGE_PROMPT and "suggestedPrimary" in IMAGE_PROMPT


def test_an_object_with_tags_and_proposals_is_read():
    parsed = read(reply(tags=[("vault", 0.8)], proposals=[proposal("balancing on a rail", 0.6)]))
    assert names(parsed.tags) == [("vault", 0.8)]
    assert parsed.proposals == [ProposedTag("balancing-on-a-rail", 0.6, "balance")]


def test_a_bare_list_still_gives_tags_and_no_proposals():
    parsed = read('[{"name": "rail", "confidence": 0.3}]')
    assert names(parsed.tags) == [("rail", 0.3)] and parsed.proposals == []


def test_an_object_with_only_proposals_is_a_readable_answer():
    parsed = read('{"proposals": [{"name": "kerb", "confidence": 0.5, "suggestedPrimary": null}]}')
    assert parsed.tags == [] and parsed.proposals == [ProposedTag("kerb", 0.5, None)]


def test_an_object_with_neither_list_cannot_be_read():
    assert parse_reply('{"colour": "red"}', known()) is None
    assert parse_reply('{"tags": 3, "proposals": "x"}', known()) is None


def test_a_proposals_list_that_is_not_a_list_of_objects_is_ignored_but_the_tags_are_kept():
    parsed = read('{"tags": [{"name": "vault", "confidence": 0.8}], "proposals": ["kerb"]}')
    assert names(parsed.tags) == [("vault", 0.8)] and parsed.proposals == []


def test_at_most_three_proposals_are_kept_the_most_confident_first():
    many = [proposal(f"idea-{i}", i / 10, None) for i in range(1, 8)]
    assert [p.name for p in read(reply(proposals=many)).proposals] == ["idea-7", "idea-6", "idea-5"]


def test_a_repeated_proposal_keeps_its_highest_confidence_and_its_first_suggestion():
    parsed = read(reply(proposals=[proposal("kerb", 0.2, None), proposal("Kerb", 0.9, "rail"), proposal("kerb", 0.5, "vault")]))
    assert parsed.proposals == [ProposedTag("kerb", 0.9, "rail")]


def test_proposals_with_no_usable_confidence_are_skipped():
    bad = [{"name": "kerb"}, {"name": "ledge", "confidence": "high"}, {"name": "step", "confidence": True}, {"name": 5, "confidence": 0.5}, "text"]
    assert read(reply(proposals=bad)).proposals == []


@pytest.mark.parametrize("bad", ["", "   ", "-", "a--b", "x" * 41, "has/slash", "two. words", "-lead", "trail-"])
def test_a_proposed_name_that_is_not_a_valid_tag_name_is_dropped(bad):
    assert read(reply(proposals=[proposal(bad)])).proposals == []


def test_a_proposed_name_with_the_reserved_apple_prefix_is_dropped():
    assert read(reply(proposals=[proposal("Apple-Dog")])).proposals == []


def test_a_proposed_name_that_is_an_existing_tag_the_user_excluded_is_dropped():
    parsed = read(reply(proposals=[proposal("secret")]), known(hidden=("secret",)))
    assert parsed.proposals == [] and parsed.tags == []


def test_a_previously_rejected_proposal_is_dropped():
    parsed = read(reply(proposals=[proposal("Kerb"), proposal("ledge", 0.4, None)]), known(rejected=("kerb",)))
    assert [p.name for p in parsed.proposals] == ["ledge"]


def test_a_proposal_that_is_an_offered_tag_is_a_normal_tag_result_keeping_the_higher_confidence():
    parsed = read(reply(tags=[("rail", 0.4)], proposals=[proposal("Rail", 0.9)]))
    assert names(parsed.tags) == [("rail", 0.9)] and parsed.proposals == []
    parsed = read(reply(tags=[("rail", 0.8)], proposals=[proposal("rail", 0.3)]))
    assert names(parsed.tags) == [("rail", 0.8)] and parsed.proposals == []


def test_a_proposal_that_is_an_alias_is_rewritten_to_its_tag_with_the_proposals_confidence():
    parsed = read(reply(tags=[("balance", 0.5)], proposals=[proposal("Rail Walking", 0.9, None)]), known(aliases={"rail-walking": "balance"}))
    assert names(parsed.tags) == [("balance", 0.9)] and parsed.proposals == []


def test_a_tag_written_as_an_alias_is_rewritten_too():
    parsed = read('[{"name": "Rail Walking", "confidence": 0.7}]', known(aliases={"rail-walking": "balance"}))
    assert names(parsed.tags) == [("balance", 0.7)]


def test_an_alias_of_a_tag_that_is_not_offered_is_dropped():
    parsed = read(reply(proposals=[proposal("sneaky")]), known(hidden=("secret",), aliases={"sneaky": "secret"}))
    assert parsed.tags == [] and parsed.proposals == []


def test_a_suggestion_that_is_not_an_offered_tag_is_treated_as_none_and_an_offered_one_in_another_form_is_kept():
    parsed = read(
        reply(proposals=[proposal("ledge", 0.4, " Rail "), proposal("step", 0.3, "secret"), proposal("lip", 0.2, "rail-walking")]),
        known(hidden=("secret",), aliases={"rail-walking": "rail"}),
    )
    assert {p.name: p.suggested_primary for p in parsed.proposals} == {"ledge": "rail", "step": None, "lip": None}


def test_the_final_answer_is_chosen_by_what_it_yields_tags_or_proposals():
    text = reply(proposals=[proposal("kerb")]) + " and then the example " + reply(tags=[("dog", 0.9)])
    assert [p.name for p in read(text).proposals] == ["kerb"]


def test_a_proposals_only_answer_with_nothing_usable_is_a_readable_empty_answer():
    parsed = read(reply(proposals=[proposal("kerb")]), known(rejected=("kerb",)))
    assert parsed.tags == [] and parsed.proposals == []


def test_a_huge_proposals_list_is_read_quickly_and_bounded():
    big = [proposal(f"idea-{i}", 0.5, None) for i in range(2_000)]
    started = time.monotonic()
    parsed = read(reply(proposals=big))
    assert len(parsed.proposals) == 3 and time.monotonic() - started < 5


def test_a_reply_of_a_hundred_thousand_brackets_is_unreadable_and_quick_for_replies_too():
    for text in ("[" * 100_000, '{"proposals": ' * 50_000):
        started = time.monotonic()
        assert parse_reply(text, known()) is None
        assert time.monotonic() - started < 5
