import time

from collector_server.tagging.model_answer import ChosenTag, build_messages, parse_answer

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
