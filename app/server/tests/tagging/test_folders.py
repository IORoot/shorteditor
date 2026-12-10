from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.main import create_default_app
from collector_server.shared.clock import SystemClock
from collector_server.shared.database import Database
from collector_server.tagging.api import build_tagging_router
from collector_server.tagging.file_repository import FileRepository
from collector_server.tagging.folder_repository import TaggingFolderRepository
from collector_server.tagging.tag_repository import TagRepository


def make_client(db: Database) -> TestClient:
    app = FastAPI()
    app.include_router(build_tagging_router(TaggingFolderRepository(db), FileRepository(db), TagRepository(db), SystemClock()))
    return TestClient(app)


def test_the_list_starts_empty(db):
    assert make_client(db).get("/api/tagging/folders").json() == []


def test_an_added_folder_is_listed(db, tmp_path):
    client = make_client(db)
    added = client.post("/api/tagging/folders", json={"path": str(tmp_path)})
    assert added.status_code == 201
    assert added.json()["path"] == str(tmp_path)
    assert [f["path"] for f in client.get("/api/tagging/folders").json()] == [str(tmp_path)]


def test_folders_are_listed_in_the_order_they_were_added(db, tmp_path):
    client = make_client(db)
    for name in ("b", "a"):
        (tmp_path / name).mkdir()
        client.post("/api/tagging/folders", json={"path": str(tmp_path / name)})
    assert [f["path"] for f in client.get("/api/tagging/folders").json()] == [str(tmp_path / "b"), str(tmp_path / "a")]


def test_a_trailing_slash_is_dropped(db, tmp_path):
    client = make_client(db)
    added = client.post("/api/tagging/folders", json={"path": f"{tmp_path}/"})
    assert added.json()["path"] == str(tmp_path)


def test_adding_a_folder_twice_is_refused_and_listed_once(db, tmp_path):
    client = make_client(db)
    client.post("/api/tagging/folders", json={"path": str(tmp_path)})
    again = client.post("/api/tagging/folders", json={"path": f"{tmp_path}/"})
    assert again.status_code == 409
    assert again.json()["detail"] == "That folder is already in the list"
    assert len(client.get("/api/tagging/folders").json()) == 1


def test_a_link_to_a_listed_folder_is_refused_and_the_folder_listed_once(db, tmp_path):
    client = make_client(db)
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    assert client.post("/api/tagging/folders", json={"path": str(real)}).status_code == 201
    again = client.post("/api/tagging/folders", json={"path": str(link)})
    assert again.status_code == 409
    assert again.json()["detail"] == "That folder is already in the list"
    assert [f["path"] for f in client.get("/api/tagging/folders").json()] == [str(real)]


def test_a_listed_link_keeps_the_path_that_was_typed_and_blocks_the_real_folder(db, tmp_path):
    client = make_client(db)
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    assert client.post("/api/tagging/folders", json={"path": f"{link}/"}).json()["path"] == str(link)
    assert client.post("/api/tagging/folders", json={"path": str(real)}).status_code == 409


def test_a_listed_folder_that_has_gone_does_not_block_adding_another(db, tmp_path):
    client = make_client(db)
    gone = tmp_path / "gone"
    gone.mkdir()
    client.post("/api/tagging/folders", json={"path": str(gone)})
    gone.rmdir()
    assert client.post("/api/tagging/folders", json={"path": str(tmp_path)}).status_code == 201


def test_a_path_that_does_not_exist_is_refused(db, tmp_path):
    client = make_client(db)
    refused = client.post("/api/tagging/folders", json={"path": str(tmp_path / "nope")})
    assert refused.status_code == 400
    assert refused.json()["detail"] == "That folder does not exist"
    assert client.get("/api/tagging/folders").json() == []


def test_a_file_is_refused(db, tmp_path):
    client = make_client(db)
    a_file = tmp_path / "clip.mp4"
    a_file.write_text("x")
    refused = client.post("/api/tagging/folders", json={"path": str(a_file)})
    assert refused.status_code == 400
    assert refused.json()["detail"] == "That is not a folder"


def test_a_relative_or_empty_path_is_refused(db):
    client = make_client(db)
    assert client.post("/api/tagging/folders", json={"path": "some/where"}).status_code == 400
    assert client.post("/api/tagging/folders", json={"path": "   "}).status_code == 400


def test_a_removed_folder_leaves_the_list(db, tmp_path):
    client = make_client(db)
    folder = client.post("/api/tagging/folders", json={"path": str(tmp_path)}).json()
    assert client.delete(f"/api/tagging/folders/{folder['id']}").status_code == 204
    assert client.get("/api/tagging/folders").json() == []


def test_removing_a_folder_that_is_not_in_the_list_is_a_404(db):
    assert make_client(db).delete("/api/tagging/folders/99").status_code == 404


def test_the_list_survives_a_restart(tmp_path, monkeypatch):
    folder = tmp_path / "videos"
    folder.mkdir()
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    TestClient(create_default_app()).post("/api/tagging/folders", json={"path": str(folder)})
    restarted = TestClient(create_default_app())
    assert [f["path"] for f in restarted.get("/api/tagging/folders").json()] == [str(folder)]
