from .support import FakeSend, make_client, register, write_png

FILES = "/api/tagging/files"


def test_files_are_listed_newest_first_with_their_details(db, tmp_path):
    first = register(db, tmp_path, "a.jpg")
    second = register(db, tmp_path, "b.mp4", kind="video")
    page = make_client(db).get(FILES).json()
    assert [f["id"] for f in page["files"]] == [second, first]
    assert page["files"][0] == {
        "id": second, "name": "b.mp4", "path": str(tmp_path / "b.mp4"), "folderId": 1, "folderPath": str(tmp_path),
        "kind": "video", "status": "pending", "missing": False, "tags": [], "reviewTags": [], "waitingForReview": False, "stamp": None, "stale": False, "staleReason": None,
    }
    assert page["hasMore"] is False


def test_the_list_pages_with_a_cursor(db, tmp_path):
    ids = [register(db, tmp_path, f"{n}.jpg") for n in range(5)]
    client = make_client(db)
    first = client.get(FILES, params={"limit": 2}).json()
    assert [f["id"] for f in first["files"]] == [ids[4], ids[3]] and first["hasMore"] is True
    second = client.get(FILES, params={"limit": 2, "before": ids[3]}).json()
    assert [f["id"] for f in second["files"]] == [ids[2], ids[1]] and second["hasMore"] is True
    last = client.get(FILES, params={"limit": 2, "before": ids[1]}).json()
    assert [f["id"] for f in last["files"]] == [ids[0]] and last["hasMore"] is False


def test_the_list_can_be_filtered_by_folder_and_status(db, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    write_png(tmp_path / "a.png", 10, 10)
    a = register(db, tmp_path, "a.png")
    b = register(db, other, "b.png")
    client = make_client(db, FakeSend('[{"name": "balance", "confidence": 0.5}]'))
    client.post("/api/tagging/tags", json={"name": "balance"})
    client.post(f"{FILES}/{a}/tag")
    folder_of_b = client.get(FILES).json()["files"][0]["folderId"]
    assert [f["id"] for f in client.get(FILES, params={"folderId": folder_of_b}).json()["files"]] == [b]
    assert [f["id"] for f in client.get(FILES, params={"status": "tagged"}).json()["files"]] == [a]
    assert [f["id"] for f in client.get(FILES, params={"status": "pending"}).json()["files"]] == [b]
    assert client.get(FILES, params={"status": "bogus"}).status_code == 400


def test_tagged_files_list_their_tags_by_confidence_and_their_stamp(db, tmp_path):
    write_png(tmp_path / "a.png", 10, 10)
    a = register(db, tmp_path, "a.png")
    client = make_client(db, FakeSend('[{"name": "rail", "confidence": 0.7}, {"name": "balance", "confidence": 0.9}]'))
    client.post("/api/tagging/tags", json={"name": "balance"})
    client.post("/api/tagging/tags", json={"name": "rail"})
    client.post(f"{FILES}/{a}/tag")
    (entry,) = client.get(FILES).json()["files"]
    assert entry["tags"] == [{"name": "balance", "confidence": 0.9}, {"name": "rail", "confidence": 0.7}]
    assert entry["stamp"]["engine"] == "openrouter"


def test_a_limit_out_of_range_is_rejected_with_a_400(db, tmp_path):
    register(db, tmp_path, "a.jpg")
    assert make_client(db).get(FILES, params={"limit": 0}).status_code == 400
    assert make_client(db).get(FILES, params={"limit": 100000}).status_code == 400
