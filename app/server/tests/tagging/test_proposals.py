import json
import sqlite3
from urllib.parse import quote

import pytest

from collector_server.tagging.file_repository import FileRepository
from collector_server.tagging.folder_repository import TaggingFolderRepository
from collector_server.tagging.proposal_queue import ProposalQueue
from collector_server.tagging.tag_repository import TagRepository

from .support import FakeSend, make_client, register, write_png

API = "/api/tagging"
PROPOSALS = f"{API}/review/proposals"


def reply(tags=(), proposals=()):
    return json.dumps({"tags": [{"name": n, "confidence": c} for n, c in tags], "proposals": [p for p in proposals]})


def proposed(name, confidence=0.7, primary=None):
    return {"name": name, "confidence": confidence, "suggestedPrimary": primary}


def url(name, action):
    return f"{PROPOSALS}/{quote(name, safe='')}/{action}"


@pytest.fixture
def send():
    return FakeSend()


@pytest.fixture
def client(db, send):
    client = make_client(db, send)
    for name in ("balance", "rail", "vault"):
        client.post(f"{API}/tags", json={"name": name})
    return client


def tag_ids(client):
    return {t["name"]: t["id"] for t in client.get(f"{API}/tags").json()["tags"]}


def version(client):
    return client.get(f"{API}/tags").json()["vocabularyVersion"]


def new_file(db, tmp_path, name):
    write_png(tmp_path / name, 20, 20)
    return register(db, tmp_path, name)


def tag_with(client, send, file_id, answer):
    send.answer = answer
    response = client.post(f"{API}/files/{file_id}/tag")
    assert response.status_code == 200, response.text
    return response.json()


def listed(client):
    return client.get(PROPOSALS).json()


def file_listing(client, file_id):
    return next(f for f in client.get(f"{API}/files").json()["files"] if f["id"] == file_id)


# --- proposals from the model ---


def test_a_proposal_from_the_model_waits_in_the_proposal_list_with_its_suggested_tag(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    listing = tag_with(client, send, file_id, reply(tags=[("vault", 0.9)], proposals=[proposed("Balancing on a Rail", 0.8, "balance")]))
    assert listing["tags"] == [{"name": "vault", "confidence": 0.9}]  # nothing is applied for the proposal
    page = listed(client)
    assert page == {
        "items": [{"name": "balancing-on-a-rail", "suggestedPrimaryId": tag_ids(client)["balance"], "suggestedPrimaryName": "balance", "fileCount": 1, "confidence": 0.8, "examples": ["a.png"]}],
        "total": 1, "hasMore": False,
    }


def test_the_prompt_sent_asks_for_proposals(db, tmp_path, client, send):
    tag_with(client, send, new_file(db, tmp_path, "a.png"), "[]")
    assert "proposals" in send.prompt_text()


def test_the_same_wording_from_many_files_is_one_proposal_with_the_highest_confidence_and_up_to_three_examples(db, tmp_path, client, send):
    for index, confidence in enumerate((0.4, 0.9, 0.5, 0.6)):
        tag_with(client, send, new_file(db, tmp_path, f"f{index}.png"), reply(proposals=[proposed("kerb", confidence)]))
    (item,) = listed(client)["items"]
    assert (item["name"], item["fileCount"], item["confidence"]) == ("kerb", 4, 0.9)
    assert len(item["examples"]) == 3 and set(item["examples"]) <= {"f0.png", "f1.png", "f2.png", "f3.png"}
    assert listed(client)["total"] == 1


def test_the_first_suggestion_stays_and_conflicting_suggestions_keep_the_most_frequent(db, tmp_path, client, send):
    ids = tag_ids(client)
    answers = [("a", None), ("b", "rail"), ("c", "vault"), ("d", "vault"), ("e", "rail"), ("f", "vault")]
    for name, primary in answers:
        tag_with(client, send, new_file(db, tmp_path, f"{name}.png"), reply(proposals=[proposed("kerb", 0.5, primary)]))
    item = listed(client)["items"][0]
    assert item["suggestedPrimaryId"] == ids["vault"] and item["suggestedPrimaryName"] == "vault"


def test_a_first_suggestion_is_kept_when_later_files_suggest_nothing(db, tmp_path, client, send):
    tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(proposals=[proposed("kerb", 0.5, "rail")]))
    tag_with(client, send, new_file(db, tmp_path, "b.png"), reply(proposals=[proposed("kerb", 0.5, None)]))
    assert listed(client)["items"][0]["suggestedPrimaryName"] == "rail"


def test_a_suggestion_that_is_not_a_tag_is_treated_as_none(db, tmp_path, client, send):
    tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(proposals=[proposed("kerb", 0.5, "dragons")]))
    item = listed(client)["items"][0]
    assert item["suggestedPrimaryId"] is None and item["suggestedPrimaryName"] is None


def test_a_bare_list_answer_adds_no_proposals(db, tmp_path, client, send):
    tag_with(client, send, new_file(db, tmp_path, "a.png"), '[{"name": "rail", "confidence": 0.9}]')
    assert listed(client) == {"items": [], "total": 0, "hasMore": False}


def test_proposals_are_ordered_by_name_and_paged(db, tmp_path, client, send):
    plan = {"zeta": 3, "alpha": 1, "mid": 2, "beta": 1}
    count = 0
    for name, files in plan.items():
        for _ in range(files):
            count += 1
            tag_with(client, send, new_file(db, tmp_path, f"f{count}.png"), reply(proposals=[proposed(name)]))
    everything = listed(client)
    assert [i["name"] for i in everything["items"]] == ["alpha", "beta", "mid", "zeta"]
    assert [i["fileCount"] for i in everything["items"]] == [1, 1, 2, 3]
    first = client.get(PROPOSALS, params={"limit": 2}).json()
    assert [i["name"] for i in first["items"]] == ["alpha", "beta"] and first["hasMore"] and first["total"] == 4
    second = client.get(PROPOSALS, params={"limit": 2, "before": first["items"][-1]["name"]}).json()
    assert [i["name"] for i in second["items"]] == ["mid", "zeta"] and not second["hasMore"] and second["total"] == 4


def test_paging_neither_skips_nor_repeats_a_proposal_whose_file_count_changes_between_pages(db, tmp_path, client, send):
    names = [f"p{index:02d}" for index in range(25)]
    for name in names:
        tag_with(client, send, new_file(db, tmp_path, f"{name}.png"), reply(proposals=[proposed(name)]))
    first = client.get(PROPOSALS, params={"limit": 10}).json()
    tag_with(client, send, new_file(db, tmp_path, "extra.png"), reply(proposals=[proposed("p15")]))  # gains a file
    tag_with(client, send, new_file(db, tmp_path, "extra2.png"), reply(proposals=[proposed("p03")]))  # an already shown one gains a file
    seen = [i["name"] for i in first["items"]]
    cursor = seen[-1]
    while True:
        page = client.get(PROPOSALS, params={"limit": 10, "before": cursor}).json()
        seen += [i["name"] for i in page["items"]]
        if not page["hasMore"]:
            break
        cursor = page["items"][-1]["name"]
    assert seen == names


def test_a_bad_cursor_or_limit_is_a_plain_400(client):
    assert client.get(PROPOSALS, params={"before": "Not A Name!"}).status_code == 400
    assert client.get(PROPOSALS, params={"before": "1:kerb"}).status_code == 400
    assert client.get(PROPOSALS, params={"limit": 0}).status_code == 400
    assert client.get(PROPOSALS, params={"limit": 201}).status_code == 400


def test_a_file_with_a_proposal_is_waiting_for_review_until_it_is_decided(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    other = new_file(db, tmp_path, "b.png")
    tag_with(client, send, file_id, reply(proposals=[proposed("kerb")]))
    tag_with(client, send, other, reply(tags=[("vault", 0.9)]))
    assert file_listing(client, file_id)["waitingForReview"] is True
    assert file_listing(client, other)["waitingForReview"] is False
    client.post(url("kerb", "reject"))
    assert file_listing(client, file_id)["waitingForReview"] is False


def test_tagging_a_file_again_replaces_its_proposals_and_drops_a_proposal_no_file_has_left(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    other = new_file(db, tmp_path, "b.png")
    tag_with(client, send, file_id, reply(proposals=[proposed("kerb"), proposed("ledge")]))
    tag_with(client, send, other, reply(proposals=[proposed("ledge")]))
    tag_with(client, send, file_id, reply(proposals=[proposed("step")]))
    assert {i["name"]: i["fileCount"] for i in listed(client)["items"]} == {"ledge": 1, "step": 1}
    tag_with(client, send, file_id, reply(tags=[("vault", 0.9)]))
    assert [i["name"] for i in listed(client)["items"]] == ["ledge"]
    assert file_listing(client, file_id)["waitingForReview"] is False


def test_tagging_a_file_again_with_the_same_proposal_does_not_count_it_twice(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    for _ in range(2):
        tag_with(client, send, file_id, reply(proposals=[proposed("kerb")]))
    assert listed(client)["items"][0]["fileCount"] == 1


def test_a_failed_tagging_leaves_the_files_proposals(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    tag_with(client, send, file_id, reply(proposals=[proposed("kerb")]))
    send.answer = "no json at all"
    assert client.post(f"{API}/files/{file_id}/tag").status_code == 502
    assert listed(client)["total"] == 1


def test_at_most_three_proposals_are_kept_per_file(db, tmp_path, client, send):
    tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(proposals=[proposed(f"idea-{i}", i / 10) for i in range(1, 7)]))
    assert listed(client)["total"] == 3


# --- approving as another wording of a tag ---


def test_approving_as_an_alias_adds_the_wording_and_applies_the_tag_to_every_file_but_not_the_alias(db, tmp_path, client, send):
    ids = tag_ids(client)
    first, second = new_file(db, tmp_path, "a.png"), new_file(db, tmp_path, "b.png")
    tag_with(client, send, first, reply(proposals=[proposed("balancing-on-a-rail", 0.8, "balance")]))
    tag_with(client, send, second, reply(proposals=[proposed("balancing-on-a-rail", 0.3, "balance")]))
    before = version(client)
    response = client.post(url("balancing-on-a-rail", "approve"), json={"primaryTagId": ids["balance"]})
    assert response.status_code == 200, response.text
    assert response.json() == {"total": 0}
    tags = {t["name"]: t for t in client.get(f"{API}/tags").json()["tags"]}
    assert tags["balance"]["aliases"] == ["balancing-on-a-rail"] and "balancing-on-a-rail" not in tags
    assert version(client) == before + 1
    assert file_listing(client, first)["tags"] == [{"name": "balance", "confidence": 0.8}]
    assert file_listing(client, second)["tags"] == [{"name": "balance", "confidence": 0.3}]  # applied whatever the threshold
    assert listed(client)["total"] == 0
    assert file_listing(client, first)["waitingForReview"] is False
    assert db.query("SELECT COUNT(*) AS n FROM tagging_file_tags")[0]["n"] == 2


def test_the_user_may_choose_another_tag_than_the_suggestion(db, tmp_path, client, send):
    ids = tag_ids(client)
    file_id = new_file(db, tmp_path, "a.png")
    tag_with(client, send, file_id, reply(proposals=[proposed("kerb", 0.8, "balance")]))
    client.post(url("kerb", "approve"), json={"primaryTagId": ids["rail"]})
    assert file_listing(client, file_id)["tags"] == [{"name": "rail", "confidence": 0.8}]


def test_approving_without_a_choice_uses_the_suggestion(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    tag_with(client, send, file_id, reply(proposals=[proposed("kerb", 0.8, "balance")]))
    assert client.post(url("kerb", "approve")).status_code == 200
    assert file_listing(client, file_id)["tags"] == [{"name": "balance", "confidence": 0.8}]
    assert next(t for t in client.get(f"{API}/tags").json()["tags"] if t["name"] == "balance")["aliases"] == ["kerb"]


def test_approving_as_an_alias_keeps_the_higher_confidence_of_a_tag_the_file_already_has(db, tmp_path, client, send):
    ids = tag_ids(client)
    file_id = new_file(db, tmp_path, "a.png")
    tag_with(client, send, file_id, reply(tags=[("balance", 0.95)], proposals=[proposed("kerb", 0.3, None)]))
    client.post(url("kerb", "approve"), json={"primaryTagId": ids["balance"]})
    assert file_listing(client, file_id)["tags"] == [{"name": "balance", "confidence": 0.95}]
    other = new_file(db, tmp_path, "b.png")
    tag_with(client, send, other, reply(proposals=[proposed("ledge", 0.9, None)]))
    db.execute("INSERT INTO tagging_file_tags (file_id, tag_id, confidence, state) VALUES (?, ?, 0.5, 'applied')", (other, ids["rail"]))
    client.post(url("ledge", "approve"), json={"primaryTagId": ids["rail"]})
    assert file_listing(client, other)["tags"] == [{"name": "rail", "confidence": 0.9}]


def test_approving_makes_a_queued_tag_of_that_file_applied(db, tmp_path, client, send):
    ids = tag_ids(client)
    file_id = new_file(db, tmp_path, "a.png")
    tag_with(client, send, file_id, reply(tags=[("balance", 0.2)], proposals=[proposed("kerb", 0.9, None)]))
    assert file_listing(client, file_id)["reviewTags"] == [{"name": "balance", "confidence": 0.2}]
    client.post(url("kerb", "approve"), json={"primaryTagId": ids["balance"]})
    listing = file_listing(client, file_id)
    assert listing["reviewTags"] == [] and listing["tags"] == [{"name": "balance", "confidence": 0.9}]


# --- approving as a new tag ---


def test_approving_as_a_new_tag_creates_it_offered_and_applies_it_to_every_file(db, tmp_path, client, send):
    first, second = new_file(db, tmp_path, "a.png"), new_file(db, tmp_path, "b.png")
    tag_with(client, send, first, reply(proposals=[proposed("kerb", 0.8, "balance")]))
    tag_with(client, send, second, reply(proposals=[proposed("kerb", 0.4, None)]))
    before = version(client)
    response = client.post(url("kerb", "approve"), json={"primaryTagId": None})
    assert response.status_code == 200, response.text
    created = next(t for t in client.get(f"{API}/tags").json()["tags"] if t["name"] == "kerb")
    assert created["offered"] is True and created["aliases"] == []
    assert version(client) == before + 1
    assert file_listing(client, first)["tags"] == [{"name": "kerb", "confidence": 0.8}]
    assert file_listing(client, second)["tags"] == [{"name": "kerb", "confidence": 0.4}]
    assert listed(client)["total"] == 0


def test_a_new_tag_is_offered_to_the_model_next_time(db, tmp_path, client, send):
    tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(proposals=[proposed("kerb")]))
    client.post(url("kerb", "approve"), json={"primaryTagId": None})
    tag_with(client, send, new_file(db, tmp_path, "b.png"), "[]")
    assert "- kerb" in send.prompt_text()


# --- refusals change nothing ---


def snapshot(db, client):
    return (
        [tuple(r) for r in db.query("SELECT * FROM tag_names ORDER BY name")],
        [tuple(r) for r in db.query("SELECT * FROM tagging_file_tags ORDER BY file_id, tag_id")],
        [tuple(r) for r in db.query("SELECT * FROM tagging_proposals ORDER BY name, file_id")],
        [tuple(r) for r in db.query("SELECT * FROM rejected_proposals")],
        version(client),
    )


def test_approving_a_wording_that_is_now_taken_is_a_plain_409_and_changes_nothing(db, tmp_path, client, send):
    ids = tag_ids(client)
    file_id = new_file(db, tmp_path, "a.png")
    tag_with(client, send, file_id, reply(proposals=[proposed("kerb", 0.8, "balance")]))
    client.post(f"{API}/tags", json={"name": "kerb"})  # made by hand after the model proposed it
    before = snapshot(db, client)
    for body in ({"primaryTagId": ids["balance"]}, {"primaryTagId": None}, None):
        response = client.post(url("kerb", "approve"), json=body)
        assert response.status_code == 409
        assert response.json()["detail"] == "kerb is already a tag"
    assert snapshot(db, client) == before


def test_approving_to_a_tag_that_does_not_exist_is_a_404_and_changes_nothing(db, tmp_path, client, send):
    tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(proposals=[proposed("kerb")]))
    before = snapshot(db, client)
    assert client.post(url("kerb", "approve"), json={"primaryTagId": 9999}).status_code == 404
    assert snapshot(db, client) == before


def test_a_proposal_that_is_not_there_is_a_plain_404_for_approve_and_reject_and_changes_nothing(db, client):
    before = snapshot(db, client)
    for action in ("approve", "reject"):
        response = client.post(url("nothing-here", action), json={})
        assert response.status_code == 404
        assert response.json()["detail"] == "That proposed tag is not waiting for review"
    assert snapshot(db, client) == before


def test_a_decided_proposal_cannot_be_decided_again(db, tmp_path, client, send):
    tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(proposals=[proposed("kerb", 0.5, "balance")]))
    assert client.post(url("kerb", "approve")).status_code == 200
    assert client.post(url("kerb", "approve")).status_code == 404
    assert client.post(url("kerb", "reject")).status_code == 404


# --- names in the path ---


@pytest.mark.parametrize("name", ["balancing-on-a-rail", "équilibre-sur-rail", "平衡", "naïve-café"])
def test_names_with_hyphens_and_non_ascii_letters_can_be_approved_and_rejected(db, tmp_path, client, send, name):
    ids = tag_ids(client)
    first, second = new_file(db, tmp_path, "a.png"), new_file(db, tmp_path, "b.png")
    tag_with(client, send, first, reply(proposals=[proposed(name, 0.8, "balance")]))
    assert listed(client)["items"][0]["name"] == name
    assert client.post(url(name, "approve"), json={"primaryTagId": ids["balance"]}).status_code == 200
    assert name in next(t for t in client.get(f"{API}/tags").json()["tags"] if t["name"] == "balance")["aliases"]
    other = f"{name}-2"
    tag_with(client, send, second, reply(proposals=[proposed(other, 0.8)]))
    assert client.post(url(other, "reject")).status_code == 200
    assert listed(client)["total"] == 0


def test_a_name_in_the_path_is_read_in_normal_form(db, tmp_path, client, send):
    tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(proposals=[proposed("kerb")]))
    assert client.post(url("KERB", "reject")).status_code == 200


# --- rejecting ---


def test_rejecting_removes_the_proposal_and_remembers_it_and_changes_no_tag(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    tag_with(client, send, file_id, reply(tags=[("vault", 0.9)], proposals=[proposed("kerb", 0.8, "balance")]))
    before = version(client)
    response = client.post(url("kerb", "reject"))
    assert response.status_code == 200 and response.json() == {"total": 0}
    assert listed(client)["total"] == 0
    assert [r["name"] for r in db.query("SELECT name FROM rejected_proposals")] == ["kerb"]
    assert version(client) == before
    assert file_listing(client, file_id)["tags"] == [{"name": "vault", "confidence": 0.9}]


def test_a_rejected_proposal_is_not_proposed_again(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    tag_with(client, send, file_id, reply(proposals=[proposed("kerb", 0.8)]))
    client.post(url("kerb", "reject"))
    tag_with(client, send, file_id, reply(proposals=[proposed("Kerb", 0.9), proposed("ledge", 0.5)]))
    tag_with(client, send, new_file(db, tmp_path, "b.png"), reply(proposals=[proposed("kerb", 0.9)]))
    assert [i["name"] for i in listed(client)["items"]] == ["ledge"]


def test_a_rejected_wording_can_still_be_made_a_tag_or_alias_by_hand(db, tmp_path, client, send):
    ids = tag_ids(client)
    tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(proposals=[proposed("kerb"), proposed("ledge")]))
    client.post(url("kerb", "reject"))
    client.post(url("ledge", "reject"))
    assert client.post(f"{API}/tags", json={"name": "kerb"}).status_code == 201
    assert client.post(f"{API}/tags/{ids['rail']}/aliases", json={"alias": "ledge"}).status_code == 201


# --- later matches rewrite ---


def test_after_an_alias_is_approved_a_later_answer_with_that_wording_gives_the_primary_tag_and_no_proposal(db, tmp_path, client, send):
    ids = tag_ids(client)
    tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(proposals=[proposed("balancing-on-a-rail", 0.8, "balance")]))
    client.post(url("balancing-on-a-rail", "approve"), json={"primaryTagId": ids["balance"]})
    as_proposal = tag_with(client, send, new_file(db, tmp_path, "b.png"), reply(proposals=[proposed("Balancing on a Rail", 0.9, None)]))
    as_tag = tag_with(client, send, new_file(db, tmp_path, "c.png"), reply(tags=[("balancing-on-a-rail", 0.7)]))
    assert as_proposal["tags"] == [{"name": "balance", "confidence": 0.9}]
    assert as_tag["tags"] == [{"name": "balance", "confidence": 0.7}]
    assert listed(client)["total"] == 0
    assert "balancing-on-a-rail" not in send.prompt_text()  # aliases are never offered


def test_a_rewritten_proposal_goes_through_the_threshold_like_any_tag(db, tmp_path, client, send):
    ids = tag_ids(client)
    tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(proposals=[proposed("kerb", 0.8)]))
    client.post(url("kerb", "approve"), json={"primaryTagId": ids["balance"]})
    listing = tag_with(client, send, new_file(db, tmp_path, "b.png"), reply(proposals=[proposed("kerb", 0.3)]))
    assert listing["tags"] == [] and listing["reviewTags"] == [{"name": "balance", "confidence": 0.3}]


def test_a_name_that_is_a_tag_the_user_excluded_is_not_proposed(db, tmp_path, client, send):
    ids = tag_ids(client)
    client.patch(f"{API}/tags/{ids['rail']}", json={"offered": False})
    listing = tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(tags=[("vault", 0.9)], proposals=[proposed("rail", 0.9)]))
    assert listing["tags"] == [{"name": "vault", "confidence": 0.9}] and listed(client)["total"] == 0


# --- one transaction ---


def test_an_approval_that_fails_part_way_changes_nothing(db, tmp_path, client, send):
    ids = tag_ids(client)
    file_id = new_file(db, tmp_path, "a.png")
    tag_with(client, send, file_id, reply(proposals=[proposed("kerb", 0.8, "balance")]))
    for body in ({"primaryTagId": ids["balance"]}, {"primaryTagId": None}):
        before = snapshot(db, client)
        db.execute("CREATE TRIGGER fail_last BEFORE DELETE ON tagging_proposals BEGIN SELECT RAISE(ABORT, 'boom'); END")
        with pytest.raises(sqlite3.Error):
            client.post(url("kerb", "approve"), json=body)
        db.execute("DROP TRIGGER fail_last")
        assert snapshot(db, client) == before
        assert listed(client)["total"] == 1


def test_a_rejection_that_fails_part_way_changes_nothing(db, tmp_path, client, send):
    tag_with(client, send, new_file(db, tmp_path, "a.png"), reply(proposals=[proposed("kerb", 0.8)]))
    before = snapshot(db, client)
    db.execute("CREATE TRIGGER fail_last BEFORE DELETE ON tagging_proposals BEGIN SELECT RAISE(ABORT, 'boom'); END")
    with pytest.raises(sqlite3.Error):
        client.post(url("kerb", "reject"))
    db.execute("DROP TRIGGER fail_last")
    assert snapshot(db, client) == before
    assert db.query("SELECT COUNT(*) AS n FROM rejected_proposals")[0]["n"] == 0


def test_re_tagging_that_fails_part_way_keeps_the_old_tags_and_proposals(db, tmp_path, client, send):
    file_id = new_file(db, tmp_path, "a.png")
    tag_with(client, send, file_id, reply(tags=[("vault", 0.9)], proposals=[proposed("kerb")]))
    db.execute("CREATE TRIGGER fail_stamp BEFORE UPDATE ON tagging_files BEGIN SELECT RAISE(ABORT, 'boom'); END")
    send.answer = reply(proposals=[proposed("ledge")])
    with pytest.raises(sqlite3.Error):
        client.post(f"{API}/files/{file_id}/tag")
    db.execute("DROP TRIGGER fail_stamp")
    assert [i["name"] for i in listed(client)["items"]] == ["kerb"]
    assert file_listing(client, file_id)["tags"] == [{"name": "vault", "confidence": 0.9}]


# --- existing databases ---


def test_the_proposal_tables_are_added_to_a_database_made_before_them(db):
    TagRepository(db)
    FileRepository(db)
    db.execute("DROP TABLE tagging_proposals")
    db.execute("DROP TABLE rejected_proposals")
    files, tags = FileRepository(db), TagRepository(db)
    queue = ProposalQueue(db, tags)
    assert queue.page().total == 0 and files.get(1) is None
    ProposalQueue(db, tags)  # and again, with the tables there
    TaggingFolderRepository(db)
