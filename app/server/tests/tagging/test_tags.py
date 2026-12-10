import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.shared.clock import SystemClock
from collector_server.shared.database import Database
from collector_server.tagging.api import build_tagging_router
from collector_server.tagging.file_repository import FileRepository
from collector_server.tagging.folder_repository import TaggingFolderRepository
from collector_server.tagging.tag_repository import TagRepository

TAGS = "/api/tagging/tags"


def make_client(db: Database) -> TestClient:
    app = FastAPI()
    app.include_router(build_tagging_router(TaggingFolderRepository(db), FileRepository(db), TagRepository(db), SystemClock()))
    return TestClient(app)


def add(client: TestClient, name: str, **extra):
    return client.post(TAGS, json={"name": name, **extra})


def listing(client: TestClient, search: str | None = None) -> dict:
    return client.get(TAGS, params={"search": search} if search is not None else None).json()


def version(client: TestClient) -> int:
    return listing(client)["vocabularyVersion"]


def test_the_list_starts_empty_at_version_zero(db):
    assert listing(make_client(db)) == {"tags": [], "vocabularyVersion": 0}


def test_a_new_tag_is_listed_with_no_aliases_and_offered_by_default(db):
    client = make_client(db)
    created = add(client, "rail")
    assert created.status_code == 201
    assert created.json() == {"id": created.json()["id"], "name": "rail", "aliases": [], "offered": True}
    assert listing(client)["tags"] == [created.json()]


def test_a_tag_can_be_made_not_offered(db):
    client = make_client(db)
    assert add(client, "rail", offered=False).json()["offered"] is False


def test_names_are_stored_in_normal_form(db):
    client = make_client(db)
    assert add(client, "  Balance   Beam ").json()["name"] == "balance-beam"
    assert add(client, "Café").json()["name"] == "café"
    tag_id = add(client, "bar").json()["id"]
    assert client.post(f"{TAGS}/{tag_id}/aliases", json={"alias": "Uneven  Bars"}).json()["aliases"] == ["uneven-bars"]


def test_tags_are_listed_in_name_order(db):
    client = make_client(db)
    for name in ("vault", "beam", "floor"):
        add(client, name)
    assert [t["name"] for t in listing(client)["tags"]] == ["beam", "floor", "vault"]


@pytest.mark.parametrize("name", ["", "   ", "a_b", "a/b", "rail!", "-rail", "rail-", "a--b", "a - b", "x" * 41, "😀"])
def test_names_that_cannot_work_are_refused_with_400(db, name):
    client = make_client(db)
    refused = add(client, name)
    assert refused.status_code == 400
    assert refused.json()["detail"]
    assert listing(client)["tags"] == []


def test_the_longest_allowed_name_is_accepted(db):
    assert add(make_client(db), "x" * 40).status_code == 201


def test_the_apple_prefix_is_reserved_for_tags_and_aliases(db):
    client = make_client(db)
    refused = add(client, "Apple-Pie")
    assert refused.status_code == 400
    assert "apple-" in refused.json()["detail"]
    tag_id = add(client, "pie").json()["id"]
    assert client.post(f"{TAGS}/{tag_id}/aliases", json={"alias": "apple-pie"}).status_code == 400
    assert client.patch(f"{TAGS}/{tag_id}", json={"name": "apple-pie"}).status_code == 400
    assert add(client, "apple").status_code == 201


def test_a_tag_cannot_repeat_a_tag_name(db):
    client = make_client(db)
    add(client, "rail")
    clash = add(client, "Rail")
    assert clash.status_code == 409
    assert clash.json()["detail"] == "rail is already a tag"


def test_a_tag_cannot_take_an_existing_alias(db):
    client = make_client(db)
    rail = add(client, "rail").json()["id"]
    client.post(f"{TAGS}/{rail}/aliases", json={"alias": "balance"})
    clash = add(client, "balance")
    assert clash.status_code == 409
    assert clash.json()["detail"] == "balance is already an alias of rail"


def test_an_alias_cannot_equal_a_tag_name_or_another_alias(db):
    client = make_client(db)
    rail = add(client, "rail").json()["id"]
    beam = add(client, "beam").json()["id"]
    client.post(f"{TAGS}/{rail}/aliases", json={"alias": "balance"})
    as_tag = client.post(f"{TAGS}/{rail}/aliases", json={"alias": "beam"})
    assert (as_tag.status_code, as_tag.json()["detail"]) == (409, "beam is already a tag")
    as_alias = client.post(f"{TAGS}/{beam}/aliases", json={"alias": "balance"})
    assert (as_alias.status_code, as_alias.json()["detail"]) == (409, "balance is already an alias of rail")
    own_name = client.post(f"{TAGS}/{rail}/aliases", json={"alias": "rail"})
    assert own_name.status_code == 409


def test_a_rename_cannot_take_another_tags_name_or_alias(db):
    client = make_client(db)
    rail = add(client, "rail").json()["id"]
    beam = add(client, "beam").json()["id"]
    client.post(f"{TAGS}/{rail}/aliases", json={"alias": "balance"})
    assert client.patch(f"{TAGS}/{beam}", json={"name": "rail"}).status_code == 409
    assert client.patch(f"{TAGS}/{beam}", json={"name": "balance"}).status_code == 409
    assert listing(client)["tags"][0]["name"] == "beam"


def test_a_clash_leaves_the_list_and_version_as_they_were(db):
    client = make_client(db)
    add(client, "rail")
    before = listing(client)
    add(client, "rail")
    assert listing(client) == before


def test_a_tag_can_be_renamed_and_the_old_name_is_free_again(db):
    client = make_client(db)
    tag = add(client, "rail").json()
    renamed = client.patch(f"{TAGS}/{tag['id']}", json={"name": "Hand Rail"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "hand-rail"
    assert add(client, "rail").status_code == 201


def test_aliases_can_be_added_and_removed(db):
    client = make_client(db)
    tag_id = add(client, "rail").json()["id"]
    client.post(f"{TAGS}/{tag_id}/aliases", json={"alias": "pole"})
    added = client.post(f"{TAGS}/{tag_id}/aliases", json={"alias": "balance"})
    assert added.status_code == 201
    assert added.json()["aliases"] == ["balance", "pole"]
    removed = client.delete(f"{TAGS}/{tag_id}/aliases/Balance")
    assert removed.status_code == 200
    assert removed.json()["aliases"] == ["pole"]
    assert add(client, "balance").status_code == 201


def test_a_missing_tag_is_a_404(db):
    client = make_client(db)
    assert client.patch(f"{TAGS}/99", json={"name": "x"}).status_code == 404
    assert client.post(f"{TAGS}/99/aliases", json={"alias": "x"}).status_code == 404
    assert client.delete(f"{TAGS}/99/aliases/x").status_code == 404


def test_search_finds_tags_by_name_and_by_alias_ignoring_case(db):
    client = make_client(db)
    rail = add(client, "rail").json()["id"]
    client.post(f"{TAGS}/{rail}/aliases", json={"alias": "balance-pole"})
    add(client, "vault")
    assert [t["name"] for t in listing(client, "RAI")["tags"]] == ["rail"]
    found = listing(client, "Balance")["tags"]
    assert [t["name"] for t in found] == ["rail"]
    assert found[0]["aliases"] == ["balance-pole"]
    assert listing(client, "nothing")["tags"] == []


def test_search_matches_the_normal_form_of_the_text_typed(db):
    client = make_client(db)
    add(client, "balance-beam")
    assert [t["name"] for t in listing(client, "Balance Beam")["tags"]] == ["balance-beam"]


def test_search_treats_percent_and_underscore_as_plain_text(db):
    client = make_client(db)
    add(client, "rail")
    assert listing(client, "%")["tags"] == []
    assert listing(client, "_")["tags"] == []


def test_an_empty_search_lists_everything(db):
    client = make_client(db)
    add(client, "rail")
    assert len(listing(client, "  ")["tags"]) == 1


def test_the_offered_flag_can_be_switched(db):
    client = make_client(db)
    tag_id = add(client, "rail").json()["id"]
    off = client.patch(f"{TAGS}/{tag_id}", json={"offered": False})
    assert off.json()["offered"] is False
    assert client.patch(f"{TAGS}/{tag_id}", json={"offered": True}).json()["offered"] is True


def test_the_vocabulary_version_goes_up_by_one_for_each_change(db):
    client = make_client(db)
    tag_id = add(client, "rail").json()["id"]
    assert version(client) == 1
    client.patch(f"{TAGS}/{tag_id}", json={"name": "bar"})
    assert version(client) == 2
    client.post(f"{TAGS}/{tag_id}/aliases", json={"alias": "pole"})
    assert version(client) == 3
    client.delete(f"{TAGS}/{tag_id}/aliases/pole")
    assert version(client) == 4
    client.patch(f"{TAGS}/{tag_id}", json={"offered": False})
    assert version(client) == 5


def test_one_edit_that_changes_name_and_flag_counts_once(db):
    client = make_client(db)
    tag_id = add(client, "rail").json()["id"]
    client.patch(f"{TAGS}/{tag_id}", json={"name": "bar", "offered": False})
    assert version(client) == 2


def test_saving_unchanged_values_does_not_change_the_version(db):
    client = make_client(db)
    tag_id = add(client, "rail").json()["id"]
    client.patch(f"{TAGS}/{tag_id}", json={"name": "Rail", "offered": True})
    client.patch(f"{TAGS}/{tag_id}", json={})
    client.delete(f"{TAGS}/{tag_id}/aliases/not-there")
    assert version(client) == 1


def test_searching_and_refused_changes_do_not_change_the_version(db):
    client = make_client(db)
    add(client, "rail")
    listing(client, "rail")
    add(client, "rail")
    add(client, "")
    assert version(client) == 1


def test_the_list_and_version_survive_reopening_the_database(tmp_path):
    path = str(tmp_path / "again.db")
    first = Database(path)
    client = make_client(first)
    tag_id = add(client, "rail", offered=False).json()["id"]
    client.post(f"{TAGS}/{tag_id}/aliases", json={"alias": "pole"})
    first.close()
    reopened = make_client(Database(path))
    assert listing(reopened) == {
        "tags": [{"id": tag_id, "name": "rail", "aliases": ["pole"], "offered": False}],
        "vocabularyVersion": 2,
    }


def test_two_requests_racing_for_one_name_leave_one_tag(db):
    repository = TagRepository(db)
    results: list[str] = []

    def create() -> None:
        try:
            repository.create("rail")
            results.append("created")
        except Exception as error:  # noqa: BLE001 - the outcome is what is checked
            results.append(type(error).__name__)

    threads = [threading.Thread(target=create) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == ["TagNameClash"] * 7 + ["created"]
    assert len(repository.list()) == 1


NFD_CAFE = "café"
NFC_CAFE = "café"


def test_a_decomposed_name_is_stored_in_its_composed_form(db):
    client = make_client(db)
    created = add(client, NFD_CAFE)
    assert created.status_code == 201
    assert created.json()["name"] == NFC_CAFE


def test_search_finds_a_tag_by_either_form_of_its_name(db):
    client = make_client(db)
    add(client, NFC_CAFE)
    assert [t["name"] for t in listing(client, NFC_CAFE)["tags"]] == [NFC_CAFE]
    assert [t["name"] for t in listing(client, NFD_CAFE)["tags"]] == [NFC_CAFE]
    add(client, "other")
    assert [t["name"] for t in listing(client, "café")["tags"]] == [NFC_CAFE]


def test_a_decomposed_alias_clashes_with_the_same_composed_tag_name(db):
    client = make_client(db)
    add(client, NFC_CAFE)
    rail = add(client, "rail").json()["id"]
    assert client.post(f"{TAGS}/{rail}/aliases", json={"alias": NFD_CAFE}).status_code == 409


def test_a_missing_name_gives_the_same_400_as_an_empty_one(db):
    client = make_client(db)
    empty = add(client, "")
    missing = client.post(TAGS, json={})
    assert missing.status_code == 400
    assert missing.json() == empty.json()
    tag_id = add(client, "rail").json()["id"]
    empty_alias = client.post(f"{TAGS}/{tag_id}/aliases", json={"alias": ""})
    missing_alias = client.post(f"{TAGS}/{tag_id}/aliases", json={})
    assert missing_alias.status_code == 400
    assert missing_alias.json() == empty_alias.json()


def test_the_repository_returns_the_list_and_version_from_one_read(db):
    repository = TagRepository(db)
    repository.create("rail")
    tags, version = repository.list_with_version()
    assert [t.name for t in tags] == ["rail"]
    assert version == 1
    assert repository.list_with_version("zzz") == ([], 1)


def test_the_list_endpoint_reads_the_pair_in_one_call(db):
    repository = TagRepository(db)
    repository.create("rail")
    app = FastAPI()
    app.include_router(build_tagging_router(TaggingFolderRepository(db), FileRepository(db), repository, SystemClock()))

    def refuse(*_args, **_kwargs):
        raise AssertionError("the list and the version must come from list_with_version")

    repository.list = refuse  # type: ignore[method-assign]
    repository.vocabulary_version = refuse  # type: ignore[method-assign]
    body = TestClient(app).get(TAGS).json()
    assert body["vocabularyVersion"] == 1
    assert [t["name"] for t in body["tags"]] == ["rail"]
