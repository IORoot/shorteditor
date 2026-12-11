import json
import sqlite3

import pytest

from collector_server.shared.database import Database
from collector_server.tagging.file_repository import FileRepository

from .support import FakeSend, make_client, register, write_png

OPTIONS = "/api/tagging/options"
REVIEW = "/api/tagging/review"


def answer(*pairs):
    return json.dumps([{"name": name, "confidence": confidence} for name, confidence in pairs])


def setup_tags(client, *names):
    return {name: client.post("/api/tagging/tags", json={"name": name}).json()["id"] for name in names}


def image(db, tmp_path, name):
    write_png(tmp_path / name, 20, 20)
    return register(db, tmp_path, name)


def tag(client, file_id):
    response = client.post(f"/api/tagging/files/{file_id}/tag")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def send():
    return FakeSend()


@pytest.fixture
def client(db, send):
    client = make_client(db, send)
    setup_tags(client, "a", "b", "c", "d", "e", "f", "g")
    return client


# --- the threshold option ---


def test_the_threshold_defaults_to_sixty_percent(db):
    assert make_client(db).get(OPTIONS).json()["threshold"] == 0.6


def test_the_threshold_can_be_changed_and_is_kept(db):
    client = make_client(db)
    assert client.patch(OPTIONS, json={"threshold": 0.75}).json()["threshold"] == 0.75
    assert make_client(db).get(OPTIONS).json()["threshold"] == 0.75


@pytest.mark.parametrize("value", [0, 1, 0.0, 1.0])
def test_the_threshold_may_be_zero_or_one(db, value):
    assert make_client(db).patch(OPTIONS, json={"threshold": value}).status_code == 200


@pytest.mark.parametrize("value", [-0.1, 1.01, 5, "high", True, [0.5]])
def test_a_threshold_out_of_range_or_not_a_number_is_refused_with_a_plain_message_and_nothing_changes(db, value):
    client = make_client(db)
    client.patch(OPTIONS, json={"threshold": 0.7})
    response = client.patch(OPTIONS, json={"threshold": value, "maxTags": 3})
    assert response.status_code == 400
    assert "Threshold" in response.json()["detail"]
    assert client.get(OPTIONS).json()["threshold"] == 0.7
    assert client.get(OPTIONS).json()["maxTags"] == 5  # the other value in the same request was not saved either


# --- splitting tags when a file is tagged ---


def test_a_tag_exactly_at_the_threshold_is_applied_and_one_below_it_is_queued(db, tmp_path, client, send):
    client.patch(OPTIONS, json={"threshold": 0.6})
    send.answer = answer(("a", 0.9), ("b", 0.6), ("c", 0.59))
    body = tag(client, image(db, tmp_path, "x.png"))
    assert body["tags"] == [{"name": "a", "confidence": 0.9}, {"name": "b", "confidence": 0.6}]
    assert body["reviewTags"] == [{"name": "c", "confidence": 0.59}]
    assert body["status"] == "tagged"
    assert body["waitingForReview"] is True


def test_a_file_with_nothing_queued_is_not_waiting_for_review(db, tmp_path, client, send):
    send.answer = answer(("a", 0.9))
    body = tag(client, image(db, tmp_path, "x.png"))
    assert body["reviewTags"] == [] and body["waitingForReview"] is False


def test_the_cap_applies_to_applied_tags_and_to_queued_tags_separately_best_first(db, tmp_path, client, send):
    client.patch(OPTIONS, json={"maxTags": 2, "threshold": 0.5})
    send.answer = answer(("a", 0.9), ("b", 0.8), ("c", 0.7), ("d", 0.4), ("e", 0.45), ("f", 0.3), ("g", 0.1))
    body = tag(client, image(db, tmp_path, "x.png"))
    assert [t["name"] for t in body["tags"]] == ["a", "b"]
    assert [t["name"] for t in body["reviewTags"]] == ["e", "d"]


def test_tagging_again_replaces_both_applied_and_queued_tags(db, tmp_path, client, send):
    file_id = image(db, tmp_path, "x.png")
    send.answer = answer(("a", 0.9), ("b", 0.2))
    tag(client, file_id)
    send.answer = answer(("c", 0.8), ("d", 0.1))
    body = tag(client, file_id)
    assert [t["name"] for t in body["tags"]] == ["c"]
    assert [t["name"] for t in body["reviewTags"]] == ["d"]
    assert db.query("SELECT COUNT(*) AS n FROM tagging_file_tags")[0]["n"] == 2
    assert client.get(REVIEW).json()["total"] == 1


def test_the_files_list_shows_queued_tags_apart_from_applied_ones(db, tmp_path, client, send):
    send.answer = answer(("a", 0.9), ("b", 0.2))
    file_id = image(db, tmp_path, "x.png")
    tag(client, file_id)
    entry = client.get("/api/tagging/files").json()["files"][0]
    assert entry["tags"] == [{"name": "a", "confidence": 0.9}]
    assert entry["reviewTags"] == [{"name": "b", "confidence": 0.2}]
    assert entry["waitingForReview"] is True


def test_a_changed_threshold_does_not_move_tags_already_stored(db, tmp_path, client, send):
    send.answer = answer(("a", 0.9), ("b", 0.4))
    tag(client, image(db, tmp_path, "x.png"))
    client.patch(OPTIONS, json={"threshold": 0.1})
    entry = client.get("/api/tagging/files").json()["files"][0]
    assert [t["name"] for t in entry["tags"]] == ["a"] and [t["name"] for t in entry["reviewTags"]] == ["b"]


# --- storage ---


def test_an_old_file_tags_table_without_a_state_column_is_migrated_and_its_rows_are_applied(tmp_path):
    path = str(tmp_path / "old.db")
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE tagging_files (id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL UNIQUE, path TEXT NOT NULL, folder_id INTEGER NOT NULL, size INTEGER NOT NULL, kind TEXT NOT NULL, first_seen_at TEXT NOT NULL, status TEXT NOT NULL)")
    raw.execute("CREATE TABLE tagging_file_tags (file_id INTEGER NOT NULL REFERENCES tagging_files(id), tag_id INTEGER NOT NULL, confidence REAL NOT NULL, PRIMARY KEY (file_id, tag_id))")
    raw.execute("INSERT INTO tagging_files VALUES (1, 'fp', '/x/a.png', 1, 1, 'image', 't', 'tagged')")
    raw.execute("INSERT INTO tagging_file_tags VALUES (1, 7, 0.3)")
    raw.commit()
    raw.close()
    db = Database(path)
    try:
        FileRepository(db)
        FileRepository(db)  # starting again must not try to add the column twice
        assert [(r["tag_id"], r["state"], r["confidence"]) for r in db.query("SELECT * FROM tagging_file_tags")] == [(7, "applied", 0.3)]
    finally:
        db.close()


def test_a_database_made_before_decisions_and_rejections_is_migrated_and_its_tags_are_undecided(tmp_path):
    path = str(tmp_path / "old.db")
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE tagging_files (id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL UNIQUE, path TEXT NOT NULL, folder_id INTEGER NOT NULL, size INTEGER NOT NULL, kind TEXT NOT NULL, first_seen_at TEXT NOT NULL, status TEXT NOT NULL)")
    raw.execute("CREATE TABLE tagging_file_tags (file_id INTEGER NOT NULL REFERENCES tagging_files(id), tag_id INTEGER NOT NULL, confidence REAL NOT NULL, state TEXT NOT NULL DEFAULT 'applied', PRIMARY KEY (file_id, tag_id))")
    raw.execute("INSERT INTO tagging_files VALUES (1, 'fp', '/x/a.png', 1, 1, 'image', 't', 'tagged')")
    raw.execute("INSERT INTO tagging_file_tags (file_id, tag_id, confidence) VALUES (1, 7, 0.3)")
    raw.commit()
    raw.close()
    db = Database(path)
    try:
        FileRepository(db)
        FileRepository(db)  # starting again must not try to add the column or table twice
        assert [(r["tag_id"], r["state"], r["decided"]) for r in db.query("SELECT * FROM tagging_file_tags")] == [(7, "applied", 0)]
        assert db.query("SELECT COUNT(*) AS n FROM tagging_file_rejections")[0]["n"] == 0
    finally:
        db.close()


# --- the queue ---


def queued_file(db, tmp_path, client, send, name, *pairs):
    send.answer = answer(*pairs)
    file_id = image(db, tmp_path, name)
    tag(client, file_id)
    return file_id


def test_the_queue_lists_queued_tags_newest_file_first_with_a_total(db, tmp_path, client, send):
    first = queued_file(db, tmp_path, client, send, "one.png", ("a", 0.9), ("b", 0.3))
    second = queued_file(db, tmp_path, client, send, "two.png", ("c", 0.2))
    body = client.get(REVIEW).json()
    assert body["total"] == 2 and body["hasMore"] is False
    assert [(i["fileId"], i["fileName"], i["tagName"], i["confidence"]) for i in body["items"]] == [(second, "two.png", "c", 0.2), (first, "one.png", "b", 0.3)]
    item = body["items"][0]
    assert item["filePath"] == str(tmp_path / "two.png") and item["folderPath"] == str(tmp_path) and isinstance(item["tagId"], int)


def test_an_empty_queue(client):
    assert client.get(REVIEW).json() == {"items": [], "total": 0, "hasMore": False}


def test_the_queue_pages_with_a_cursor_even_inside_one_file(db, tmp_path, client, send):
    client.patch(OPTIONS, json={"threshold": 1.0})
    queued_file(db, tmp_path, client, send, "one.png", ("a", 0.5), ("b", 0.4), ("c", 0.3))
    queued_file(db, tmp_path, client, send, "two.png", ("d", 0.5), ("e", 0.4))
    seen, cursor = [], None
    while True:
        params = {"limit": 2, **({"before": cursor} if cursor else {})}
        page = client.get(REVIEW, params=params).json()
        assert page["total"] == 5
        seen += [i["tagName"] for i in page["items"]]
        if not page["hasMore"]:
            break
        last = page["items"][-1]
        cursor = f"{last['fileId']}:{last['tagId']}"
    assert sorted(seen) == ["a", "b", "c", "d", "e"] and len(seen) == 5


def test_a_bad_page_size_or_cursor_is_refused(client):
    assert client.get(REVIEW, params={"limit": 0}).status_code == 400
    assert client.get(REVIEW, params={"limit": 1000}).status_code == 400
    assert client.get(REVIEW, params={"before": "nonsense"}).status_code == 400


def test_approving_makes_the_tag_applied_even_beyond_the_cap_and_shrinks_the_queue(db, tmp_path, client, send):
    client.patch(OPTIONS, json={"maxTags": 1})
    file_id = queued_file(db, tmp_path, client, send, "x.png", ("a", 0.9), ("b", 0.3))
    item = client.get(REVIEW).json()["items"][0]
    response = client.post(f"{REVIEW}/{file_id}/{item['tagId']}/approve")
    assert response.status_code == 200 and response.json() == {"total": 0}
    entry = client.get("/api/tagging/files").json()["files"][0]
    assert [t["name"] for t in entry["tags"]] == ["a", "b"]
    assert entry["reviewTags"] == [] and entry["waitingForReview"] is False


def test_rejecting_removes_the_tag(db, tmp_path, client, send):
    file_id = queued_file(db, tmp_path, client, send, "x.png", ("a", 0.9), ("b", 0.3), ("c", 0.2))
    items = client.get(REVIEW).json()["items"]
    response = client.post(f"{REVIEW}/{file_id}/{items[0]['tagId']}/reject")
    assert response.json() == {"total": 1}
    entry = client.get("/api/tagging/files").json()["files"][0]
    assert [t["name"] for t in entry["tags"]] == ["a"] and [t["name"] for t in entry["reviewTags"]] == ["c" if items[0]["tagName"] == "b" else "b"]
    assert entry["status"] == "tagged"


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_acting_twice_or_on_an_applied_or_unknown_tag_is_refused_and_changes_nothing(db, tmp_path, client, send, action):
    file_id = queued_file(db, tmp_path, client, send, "x.png", ("a", 0.9), ("b", 0.3))
    tags = {i["name"]: i["id"] for i in client.get("/api/tagging/tags").json()["tags"]}
    queued = client.get(REVIEW).json()["items"][0]["tagId"]
    assert client.post(f"{REVIEW}/{file_id}/{queued}/{action}").status_code == 200
    before = db.query("SELECT * FROM tagging_file_tags ORDER BY tag_id")
    for target_file, target_tag in ((file_id, queued), (file_id, tags["a"]), (file_id, 9999), (9999, queued)):
        response = client.post(f"{REVIEW}/{target_file}/{target_tag}/{action}")
        assert response.status_code == 404
        assert response.json()["detail"] == "That tag is not waiting for review"
    assert db.query("SELECT * FROM tagging_file_tags ORDER BY tag_id") == before


def test_approve_all_applies_every_queued_tag_and_says_how_many(db, tmp_path, client, send):
    queued_file(db, tmp_path, client, send, "one.png", ("a", 0.9), ("b", 0.3))
    queued_file(db, tmp_path, client, send, "two.png", ("c", 0.2))
    assert client.post(f"{REVIEW}/approve-all").json() == {"changed": 2, "total": 0}
    assert client.get(REVIEW).json()["total"] == 0
    assert [len(f["tags"]) for f in client.get("/api/tagging/files").json()["files"]] == [1, 2]
    assert client.post(f"{REVIEW}/approve-all").json() == {"changed": 0, "total": 0}


def test_reject_all_drops_every_queued_tag_and_keeps_applied_ones(db, tmp_path, client, send):
    queued_file(db, tmp_path, client, send, "one.png", ("a", 0.9), ("b", 0.3))
    queued_file(db, tmp_path, client, send, "two.png", ("c", 0.2))
    assert client.post(f"{REVIEW}/reject-all").json() == {"changed": 2, "total": 0}
    assert db.query("SELECT COUNT(*) AS n FROM tagging_file_tags")[0]["n"] == 1


@pytest.mark.parametrize("action,applied", [("approve-all", 2), ("reject-all", 1)])
def test_the_bulk_actions_can_be_limited_to_one_file(db, tmp_path, client, send, action, applied):
    one = queued_file(db, tmp_path, client, send, "one.png", ("a", 0.9), ("b", 0.3))
    queued_file(db, tmp_path, client, send, "two.png", ("c", 0.2))
    assert client.post(f"{REVIEW}/{action}", params={"fileId": one}).json() == {"changed": 1, "total": 1}
    entries = {f["id"]: f for f in client.get("/api/tagging/files").json()["files"]}
    assert len(entries[one]["tags"]) == applied and entries[one]["reviewTags"] == []
    assert len(entries[one + 1]["reviewTags"]) == 1


def test_a_failing_bulk_action_changes_nothing(db, tmp_path, client, send):
    queued_file(db, tmp_path, client, send, "one.png", ("a", 0.9), ("b", 0.3))
    queued_file(db, tmp_path, client, send, "two.png", ("c", 0.2))
    db.execute("CREATE TRIGGER stop BEFORE UPDATE ON tagging_file_tags WHEN (SELECT COUNT(*) FROM tagging_file_tags WHERE state = 'applied') >= 2 BEGIN SELECT RAISE(ABORT, 'stop'); END")
    before = db.query("SELECT * FROM tagging_file_tags ORDER BY file_id, tag_id")
    with pytest.raises(Exception):
        client.post(f"{REVIEW}/approve-all")
    assert db.query("SELECT * FROM tagging_file_tags ORDER BY file_id, tag_id") == before
