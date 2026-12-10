import json
import sqlite3
import time

import pytest

from collector_server.tagging.file_repository import FileRepository, TaggingStamp
from collector_server.tagging.proposal_store import FileProposal
from collector_server.tagging.tag_repository import TagRepository

from collector_server.tagging.unused_tags import UnusedTags

from .support import FakeApple, FakeSend, make_client, register, write_png

UNUSED = "/api/tagging/tags/unused"
STAMP = TaggingStamp(engine="e", model="m", vocabulary_version=1, input_settings={}, tagged_at="t")


def use(db, file_id: int, *, applied=(), queued=(), proposals=()) -> None:
    FileRepository(db).replace_tags(file_id, applied=[(t, 0.9) for t in applied], queued=[(t, 0.3) for t in queued], stamp=STAMP, proposals=list(proposals))


def delete(client, ids=None):
    return client.request("DELETE", UNUSED, json=None if ids is None else {"ids": ids})


def names(client) -> list[str]:
    return [t["name"] for t in client.get(UNUSED).json()["tags"]]


def test_with_no_files_every_tag_is_unused_with_a_zero_count_sorted_by_name(db):
    tags = TagRepository(db)
    tags.create("rail")
    tag = tags.create("bar")
    tags.add_alias(tag.id, "uneven-bars")
    body = make_client(db, tags=tags).get(UNUSED).json()
    assert body["total"] == 2 and body["truncated"] is False
    assert body["tags"] == [
        {"id": tag.id, "name": "bar", "aliases": ["uneven-bars"], "fileCount": 0, "imported": False, "offered": True},
        {"id": body["tags"][1]["id"], "name": "rail", "aliases": [], "fileCount": 0, "imported": False, "offered": True},
    ]


def test_a_tag_on_a_file_is_used_applied_or_queued_and_missing_files_count(db, tmp_path):
    tags = TagRepository(db)
    applied, queued, on_missing, free = (tags.create(n).id for n in ("applied", "queued", "on-missing", "free"))
    use(db, register(db, tmp_path, "a.png"), applied=[applied], queued=[queued])
    missing = register(db, tmp_path, "b.png")
    use(db, missing, applied=[on_missing])
    db.execute("UPDATE tagging_files SET missing = 1 WHERE id = ?", (missing,))
    assert names(make_client(db, tags=tags)) == ["free"]


def test_a_tag_a_waiting_proposal_suggests_is_not_unused(db, tmp_path):
    tags = TagRepository(db)
    suggested, free = tags.create("suggested").id, tags.create("free")
    use(db, register(db, tmp_path, "a.png"), proposals=[FileProposal(name="new-thing", confidence=0.5, suggested_tag_id=suggested)])
    client = make_client(db, tags=tags)
    assert names(client) == ["free"]
    assert delete(client).json()["removed"] == 1
    assert tags.get(suggested) is not None


def test_a_tag_not_offered_to_the_model_is_listed_as_not_offered(db):
    tags = TagRepository(db)
    tags.create("quiet", offered=False)
    assert [t["offered"] for t in make_client(db, tags=tags).get(UNUSED).json()["tags"]] == [False]


def test_apple_imports_are_listed_as_imported(db):
    tags = TagRepository(db)
    tags.import_apple(["apple-beam"])
    tags.create("mine")
    listed = {t["name"]: t["imported"] for t in make_client(db, tags=tags).get(UNUSED).json()["tags"]}
    assert listed == {"apple-beam": True, "mine": False}


def test_the_list_is_capped_at_500_but_total_is_the_real_number(db):
    TagRepository(db).import_apple([f"apple-t{i:04d}" for i in range(520)])
    body = make_client(db).get(UNUSED).json()
    assert len(body["tags"]) == 500 and body["total"] == 520 and body["truncated"] is True
    assert body["tags"][0]["name"] == "apple-t0000"


def test_nothing_unused_gives_an_empty_list_and_removed_zero(db):
    client = make_client(db)
    assert client.get(UNUSED).json() == {"tags": [], "total": 0, "truncated": False}
    assert delete(client).json() == {"removed": 0, "names": [], "skipped": 0}


def test_the_route_is_not_taken_for_a_tag_id(db):
    TagRepository(db).create("rail")
    client = make_client(db)
    assert client.get(UNUSED).status_code == 200
    assert delete(client).status_code == 200


def test_delete_removes_only_unused_tags_with_their_aliases_and_leaves_files_alone(db, tmp_path):
    tags = TagRepository(db)
    keep, drop = tags.create("keep").id, tags.create("drop").id
    tags.add_alias(drop, "dropped-alias")
    file_id = register(db, tmp_path, "a.png")
    use(db, file_id, applied=[keep], proposals=[FileProposal(name="other-thing", confidence=0.7, suggested_tag_id=None)])
    db.execute("INSERT INTO rejected_proposals (name) VALUES ('nope')")
    files_before = db.query("SELECT * FROM tagging_files")
    stamps_before = db.query("SELECT * FROM tagging_stamps")
    file_tags_before = db.query("SELECT * FROM tagging_file_tags")
    proposals_before = db.query("SELECT * FROM tagging_proposals")
    client = make_client(db, tags=tags)

    assert delete(client).json() == {"removed": 1, "names": ["drop"], "skipped": 0}

    assert [t.name for t in tags.list()] == ["keep"]
    assert db.query("SELECT name FROM tag_names ORDER BY name") and [r["name"] for r in db.query("SELECT name FROM tag_names")] == ["keep"]
    assert db.query("SELECT * FROM tagging_files") == files_before
    assert db.query("SELECT * FROM tagging_stamps") == stamps_before
    assert db.query("SELECT * FROM tagging_file_tags") == file_tags_before
    assert db.query("SELECT * FROM tagging_proposals") == proposals_before
    assert [r["name"] for r in db.query("SELECT name FROM rejected_proposals")] == ["nope"]
    assert names(client) == []


def test_names_and_aliases_can_be_reused_after_delete(db):
    tags = TagRepository(db)
    tag = tags.create("rail")
    tags.add_alias(tag.id, "fence")
    delete(make_client(db, tags=tags))
    again = tags.create("rail")
    tags.add_alias(again.id, "fence")
    assert tags.get(again.id).aliases == ["fence"]


def test_delete_with_ids_removes_only_those_and_skips_tags_that_became_used(db, tmp_path):
    tags = TagRepository(db)
    a, b, c = (tags.create(n).id for n in ("a", "b", "c"))
    client = make_client(db, tags=tags)
    listed = [t["id"] for t in client.get(UNUSED).json()["tags"]]
    use(db, register(db, tmp_path, "x.png"), applied=[b])  # b is used after the list was shown
    result = delete(client, listed[:2] + [9999]).json()  # a and b asked for; c not asked for; 9999 does not exist
    assert result == {"removed": 1, "names": ["a"], "skipped": 2}
    assert sorted(t.name for t in tags.list()) == ["b", "c"]


def test_delete_all_re_checks_at_delete_time(db, tmp_path):
    tags = TagRepository(db)
    tags.create("a")
    b = tags.create("b").id
    client = make_client(db, tags=tags)
    assert client.get(UNUSED).json()["total"] == 2
    use(db, register(db, tmp_path, "x.png"), queued=[b])
    assert delete(client).json()["names"] == ["a"]


def test_a_failure_part_way_leaves_everything(db):
    tags = TagRepository(db)
    tags.create("a")
    tags.create("b")
    db.execute("CREATE TRIGGER boom BEFORE DELETE ON tags WHEN old.id = 2 BEGIN SELECT RAISE(ABORT, 'boom'); END")
    client = make_client(db, tags=tags)
    with pytest.raises(sqlite3.IntegrityError):
        delete(client)
    assert sorted(t.name for t in tags.list()) == ["a", "b"]
    assert tags.vocabulary_version() == 2


def test_the_vocabulary_version_goes_up_once_when_offered_tags_are_deleted(db):
    tags = TagRepository(db)
    for n in ("a", "b", "c"):
        tags.create(n)
    tags.import_apple(["apple-beam"])
    before = tags.vocabulary_version()
    delete(make_client(db, tags=tags))
    assert tags.vocabulary_version() == before + 1


def test_deleting_only_apple_imports_leaves_the_vocabulary_version(db):
    tags = TagRepository(db)
    tags.create("quiet", offered=False)  # an unoffered hand-made tag counts like an import: it is not offered to the model
    tags.import_apple(["apple-beam", "apple-rail"])
    before = tags.vocabulary_version()
    assert delete(make_client(db, tags=tags)).json()["removed"] == 3
    assert tags.vocabulary_version() == before


def test_an_unoffered_tag_deleted_alongside_nothing_else_does_not_bump(db):
    tags = TagRepository(db)
    tags.create("quiet", offered=False)
    before = tags.vocabulary_version()
    delete(make_client(db, tags=tags))
    assert tags.vocabulary_version() == before


def test_nothing_deleted_leaves_the_vocabulary_version(db, tmp_path):
    tags = TagRepository(db)
    used = tags.create("used").id
    use(db, register(db, tmp_path, "a.png"), applied=[used])
    before = tags.vocabulary_version()
    delete(make_client(db, tags=tags))
    assert tags.vocabulary_version() == before


def test_twenty_thousand_unused_tags_are_deleted_in_under_two_seconds(db):
    TagRepository(db).import_apple([f"apple-t{i}" for i in range(20000)])
    client = make_client(db)
    started = time.monotonic()
    result = delete(client).json()
    assert result["removed"] == 20000 and len(result["names"]) == 50
    assert time.monotonic() - started < 2


def test_tag_names_are_indexed_by_tag_id(db):
    TagRepository(db)
    indexed = [row["name"] for row in db.query("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'tag_names'")]
    assert "tag_names_by_tag" in indexed


# ---- the request body ------------------------------------------------------------------------------------------------------------

def test_an_empty_ids_list_deletes_nothing(db):
    tags = TagRepository(db)
    tags.create("a")
    tags.create("b")
    response = delete(make_client(db, tags=tags), [])
    assert response.status_code == 200 and response.json() == {"removed": 0, "names": [], "skipped": 0}
    assert [t.name for t in tags.list()] == ["a", "b"]


def raw_delete(client, content: bytes | None):
    return client.request("DELETE", UNUSED, content=content, headers={"content-type": "application/json"})


@pytest.mark.parametrize("content", [None, b"", b"{}", b'{"other": 1}'])
def test_no_body_or_an_object_without_ids_deletes_every_unused_tag(db, content):
    tags = TagRepository(db)
    tags.create("a")
    tags.create("b")
    response = raw_delete(make_client(db, tags=tags), content)
    assert response.status_code == 200 and response.json()["removed"] == 2
    assert tags.list() == []


@pytest.mark.parametrize(
    "content",
    [b"null", b'{"ids": null}', b'{"ids": true}', b'{"ids": [true]}', b'{"ids": ["7"]}', b'{"ids": [1.0]}', b'{"ids": [1.5]}', b'{"ids": [null]}', b'{"ids": 3}',
     b'{"ids": "1"}', b'{"ids": {}}', b"[1]", b"[]", b'"all"', b"7", b"not json"],
)
def test_a_body_that_is_not_an_object_with_a_list_of_whole_number_ids_is_a_plain_400_and_deletes_nothing(db, content):
    tags = TagRepository(db)
    first = tags.create("a")
    tags.create("b")
    response = raw_delete(make_client(db, tags=tags), content)
    assert response.status_code == 400
    assert isinstance(response.json()["detail"], str)
    assert len(tags.list()) == 2 and tags.get(first.id) is not None


# ---- a tag deleted while a file is being tagged ----------------------------------------------------------------------------------

def dangling(db) -> list:
    return db.query("SELECT ft.tag_id AS tag_id FROM tagging_file_tags ft LEFT JOIN tags t ON t.id = ft.tag_id WHERE t.id IS NULL")


class DeletingSend(FakeSend):
    """Answers like the model, but while the call is in progress another request deletes the tag with this id."""

    def __init__(self, db, answer: str, doomed: int) -> None:
        super().__init__(answer)
        self._db, self._doomed = db, doomed

    def __call__(self, model, messages, key):
        UnusedTags(self._db).delete([self._doomed])
        return super().__call__(model, messages, key)


def model_answer(*pairs) -> str:
    return json.dumps([{"name": name, "confidence": confidence} for name, confidence in pairs])


def test_a_tag_deleted_while_the_model_is_answering_is_not_stored_and_tagging_still_succeeds(db, tmp_path):
    write_png(tmp_path / "a.png", 100, 100)
    file_id = register(db, tmp_path, "a.png")
    tags = TagRepository(db)
    keep, gone, queued_gone, queued_keep = (tags.create(n).id for n in ("keep", "gone", "queued-gone", "queued-keep"))
    use(db, register(db, tmp_path, "b.png"), applied=[keep, queued_keep])  # these two are in use, so only the others can go
    send = DeletingSend(db, model_answer(("keep", 0.9), ("gone", 0.9), ("queued-keep", 0.1), ("queued-gone", 0.1)), gone)
    client = make_client(db, send, tags=tags)
    UnusedTags(db).delete([queued_gone])  # gone before the vocabulary is read, so never offered: not part of the race
    response = client.post(f"/api/tagging/files/{file_id}/tag")
    assert response.status_code == 200, response.text
    body = response.json()
    assert [t["name"] for t in body["tags"]] == ["keep"]
    assert [t["name"] for t in body["reviewTags"]] == ["queued-keep"]
    assert dangling(db) == []
    review = client.get("/api/tagging/review").json()
    assert review["total"] == len(review["items"]) == 1


def test_a_tag_deleted_while_the_model_is_answering_is_dropped_from_the_queue_too(db, tmp_path):
    write_png(tmp_path / "a.png", 100, 100)
    file_id = register(db, tmp_path, "a.png")
    tags = TagRepository(db)
    keep, gone = tags.create("keep").id, tags.create("gone").id
    use(db, register(db, tmp_path, "b.png"), applied=[keep])
    send = DeletingSend(db, model_answer(("keep", 0.1), ("gone", 0.1)), gone)
    client = make_client(db, send, tags=tags)
    assert client.post(f"/api/tagging/files/{file_id}/tag").status_code == 200
    assert dangling(db) == []
    review = client.get("/api/tagging/review").json()
    assert review["total"] == len(review["items"]) == 1 and review["items"][0]["tagName"] == "keep"


def test_a_proposal_suggesting_a_tag_deleted_meanwhile_keeps_its_name_but_no_suggestion(db, tmp_path):
    file_id = register(db, tmp_path, "a.png")
    tags = TagRepository(db)
    gone = tags.create("gone").id
    UnusedTags(db).delete([gone])
    FileRepository(db).replace_tags(file_id, applied=[], queued=[], stamp=STAMP, proposals=[FileProposal(name="new-thing", confidence=0.5, suggested_tag_id=gone)])
    assert [(r["name"], r["suggested_tag_id"]) for r in db.query("SELECT name, suggested_tag_id FROM tagging_proposals")] == [("new-thing", None)]


def test_an_apple_tag_deleted_just_before_the_file_is_stored_is_not_stored(db, tmp_path, monkeypatch):
    # Apple's tags are made after it has answered and then stored in a second step; a delete can commit between the two.
    write_png(tmp_path / "a.png", 100, 100)
    file_id = register(db, tmp_path, "a.png")
    tags = TagRepository(db)
    apple = FakeApple([("sky", 0.9), ("sea", 0.9)])
    client = make_client(db, tags=tags, apple=apple)
    assert client.patch("/api/tagging/options", json={"engine": "apple"}).status_code == 200
    original = FileRepository.replace_tags

    def delete_first(self, *args, **kwargs):
        UnusedTags(db).delete([tags.import_apple(["apple-sea"])["apple-sea"]])
        return original(self, *args, **kwargs)

    monkeypatch.setattr(FileRepository, "replace_tags", delete_first)
    response = client.post(f"/api/tagging/files/{file_id}/tag")
    assert response.status_code == 200, response.text
    assert [t["name"] for t in response.json()["tags"]] == ["apple-sky"]
    assert dangling(db) == []
