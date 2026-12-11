import os
import shutil

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.shared.clock import SystemClock
from collector_server.tagging import scanner
from collector_server.tagging.file_repository import FileRepository
from collector_server.tagging.folder_repository import TaggingFolderRepository
from collector_server.tagging.tag_repository import TagRepository

from .support import make_client
from collector_server.tagging.scanner import FolderScanner


def add_folder(client, path) -> int:
    return client.post("/api/tagging/folders", json={"path": str(path)}).json()["id"]


def scan(client, folder_id):
    response = client.post(f"/api/tagging/folders/{folder_id}/scan")
    assert response.status_code == 200, response.text
    return response.json()


def counts(result):
    return {k: result[k] for k in ("new", "moved", "alreadyKnown", "duplicateCopies", "unreadable")}


def test_scanning_registers_videos_and_images_and_ignores_other_files(db, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"video")
    (tmp_path / "B.JPG").write_bytes(b"image")
    (tmp_path / "notes.txt").write_bytes(b"text")
    (tmp_path / "clip.mp4.srt").write_bytes(b"subs")
    client = make_client(db)
    folder_id = add_folder(client, tmp_path)
    assert counts(scan(client, folder_id)) == {"new": 2, "moved": 0, "alreadyKnown": 0, "duplicateCopies": 0, "unreadable": 0}
    files = FileRepository(db)
    kinds = {os.path.basename(row["path"]): row["kind"] for row in db.query("SELECT path, kind FROM tagging_files")}
    assert kinds == {"a.mp4": "video", "B.JPG": "image"}
    assert files.pending_counts() == {folder_id: 2}


def test_a_new_file_record_holds_its_details(db, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"12345")
    client = make_client(db)
    folder_id = add_folder(client, tmp_path)
    scan(client, folder_id)
    row = db.query("SELECT * FROM tagging_files")[0]
    assert (row["path"], row["folder_id"], row["size"], row["status"]) == (str(tmp_path / "a.mp4"), folder_id, 5, "pending")
    assert row["fingerprint"].startswith("5-") and row["first_seen_at"]


def test_subfolders_are_scanned_and_hidden_files_and_folders_are_skipped(db, tmp_path):
    (tmp_path / "deep" / "er").mkdir(parents=True)
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "deep" / "er" / "c.mov").write_bytes(b"c")
    (tmp_path / ".hidden" / "d.mp4").write_bytes(b"d")
    (tmp_path / ".e.mp4").write_bytes(b"e")
    client = make_client(db)
    assert scan(client, add_folder(client, tmp_path))["new"] == 1


def test_links_are_not_followed(db, tmp_path):
    outside = tmp_path / "outside"
    inside = tmp_path / "inside"
    outside.mkdir()
    inside.mkdir()
    (outside / "x.mp4").write_bytes(b"x")
    (inside / "link.mp4").symlink_to(outside / "x.mp4")
    (inside / "linkdir").symlink_to(outside)
    client = make_client(db)
    assert scan(client, add_folder(client, inside))["new"] == 0


def test_scanning_again_finds_nothing_new(db, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"a")
    client = make_client(db)
    folder_id = add_folder(client, tmp_path)
    scan(client, folder_id)
    assert counts(scan(client, folder_id)) == {"new": 0, "moved": 0, "alreadyKnown": 1, "duplicateCopies": 0, "unreadable": 0}


def test_a_renamed_file_is_the_same_file(db, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"contents")
    client = make_client(db)
    folder_id = add_folder(client, tmp_path)
    scan(client, folder_id)
    os.rename(tmp_path / "a.mp4", tmp_path / "b.mp4")
    assert counts(scan(client, folder_id)) == {"new": 0, "moved": 1, "alreadyKnown": 0, "duplicateCopies": 0, "unreadable": 0}
    rows = db.query("SELECT path FROM tagging_files")
    assert [r["path"] for r in rows] == [str(tmp_path / "b.mp4")]


def test_a_moved_file_is_the_same_file_even_into_another_folder(db, tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    (one / "a.mp4").write_bytes(b"contents")
    client = make_client(db)
    first, second = add_folder(client, one), add_folder(client, two)
    scan(client, first)
    shutil.move(str(one / "a.mp4"), str(two / "a.mp4"))
    assert scan(client, second)["moved"] == 1
    assert len(db.query("SELECT id FROM tagging_files")) == 1
    listing = {f["id"]: f["pendingCount"] for f in client.get("/api/tagging/folders").json()}
    assert listing == {first: 0, second: 1}


def test_a_copy_in_the_same_scan_is_skipped_and_counted(db, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"same")
    (tmp_path / "copy.mp4").write_bytes(b"same")
    client = make_client(db)
    result = scan(client, add_folder(client, tmp_path))
    assert (result["new"], result["duplicateCopies"]) == (1, 1)
    assert len(db.query("SELECT id FROM tagging_files")) == 1


def test_a_copy_made_after_the_first_scan_is_skipped_not_treated_as_a_move(db, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"same")
    client = make_client(db)
    folder_id = add_folder(client, tmp_path)
    scan(client, folder_id)
    shutil.copy(tmp_path / "a.mp4", tmp_path / "copy.mp4")
    assert counts(scan(client, folder_id)) == {"new": 0, "moved": 0, "alreadyKnown": 1, "duplicateCopies": 1, "unreadable": 0}
    assert [r["path"] for r in db.query("SELECT path FROM tagging_files")] == [str(tmp_path / "a.mp4")]


@pytest.mark.parametrize("registered,copy", [("z.mp4", "a.mp4"), ("a.mp4", "z.mp4"), ("m.mp4", "a.mp4"), ("m.mp4", "z.mp4")])
def test_the_registered_file_stays_known_whichever_way_a_copy_sorts(db, tmp_path, registered, copy):
    (tmp_path / registered).write_bytes(b"same")
    client = make_client(db)
    folder_id = add_folder(client, tmp_path)
    scan(client, folder_id)
    shutil.copy(tmp_path / registered, tmp_path / copy)
    assert counts(scan(client, folder_id)) == {"new": 0, "moved": 0, "alreadyKnown": 1, "duplicateCopies": 1, "unreadable": 0}
    assert [r["path"] for r in db.query("SELECT path FROM tagging_files")] == [str(tmp_path / registered)]


@pytest.mark.parametrize("copy", ["a.mp4", "z.mp4"])
def test_a_hardlink_to_the_registered_file_is_a_copy_whichever_way_it_sorts(db, tmp_path, copy):
    (tmp_path / "m.mp4").write_bytes(b"same")
    client = make_client(db)
    folder_id = add_folder(client, tmp_path)
    scan(client, folder_id)
    os.link(tmp_path / "m.mp4", tmp_path / copy)
    assert counts(scan(client, folder_id)) == {"new": 0, "moved": 0, "alreadyKnown": 1, "duplicateCopies": 1, "unreadable": 0}
    assert [r["path"] for r in db.query("SELECT path FROM tagging_files")] == [str(tmp_path / "m.mp4")]


def test_files_of_equal_size_with_different_contents_are_two_files(db, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"aaaa")
    (tmp_path / "b.mp4").write_bytes(b"bbbb")
    client = make_client(db)
    assert scan(client, add_folder(client, tmp_path))["new"] == 2


def test_an_empty_file_is_registered(db, tmp_path):
    (tmp_path / "e.jpg").write_bytes(b"")
    client = make_client(db)
    assert scan(client, add_folder(client, tmp_path))["new"] == 1


def test_the_folder_list_shows_pending_files_per_folder(db, tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    (one / "a.mp4").write_bytes(b"a")
    (one / "b.mp4").write_bytes(b"b")
    client = make_client(db)
    first, second = add_folder(client, one), add_folder(client, two)
    assert [f["pendingCount"] for f in client.get("/api/tagging/folders").json()] == [0, 0]
    scan(client, first)
    assert {f["id"]: f["pendingCount"] for f in client.get("/api/tagging/folders").json()} == {first: 2, second: 0}


def test_scanning_a_folder_that_has_gone_says_the_folder_was_not_found(db, tmp_path):
    gone = tmp_path / "gone"
    gone.mkdir()
    client = make_client(db)
    folder_id = add_folder(client, gone)
    gone.rmdir()
    response = client.post(f"/api/tagging/folders/{folder_id}/scan")
    assert response.status_code == 200  # was a 400 before files could be marked missing; the files are marked, so the scan did something
    assert response.json()["folderFound"] is False


def test_scanning_a_folder_that_is_not_in_the_list_is_a_404(db):
    assert make_client(db).post("/api/tagging/folders/99/scan").status_code == 404


def test_a_file_that_cannot_be_read_is_counted_and_the_scan_goes_on(db, tmp_path, monkeypatch):
    (tmp_path / "a.mp4").write_bytes(b"a")
    (tmp_path / "locked.mp4").write_bytes(b"b")
    real = scanner.fingerprint

    def fingerprint(path):
        if os.path.basename(path) == "locked.mp4":
            raise PermissionError(path)
        return real(path)

    monkeypatch.setattr(scanner, "fingerprint", fingerprint)
    client = make_client(db)
    result = scan(client, add_folder(client, tmp_path))
    assert counts(result) == {"new": 1, "moved": 0, "alreadyKnown": 0, "duplicateCopies": 0, "unreadable": 1}
    assert [os.path.basename(r["path"]) for r in db.query("SELECT path FROM tagging_files")] == ["a.mp4"]


def test_a_file_renamed_and_a_different_file_put_at_the_old_name_is_a_move_and_a_new_file(db, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"original")
    client = make_client(db)
    folder_id = add_folder(client, tmp_path)
    scan(client, folder_id)
    os.rename(tmp_path / "a.mp4", tmp_path / "b.mp4")
    (tmp_path / "a.mp4").write_bytes(b"something else")
    assert counts(scan(client, folder_id)) == {"new": 1, "moved": 1, "alreadyKnown": 0, "duplicateCopies": 0, "unreadable": 0}
    by_size = {r["size"]: r["path"] for r in db.query("SELECT path, size FROM tagging_files")}
    assert by_size == {8: str(tmp_path / "b.mp4"), 14: str(tmp_path / "a.mp4")}


def test_two_files_that_swap_names_are_both_moves(db, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"first file")
    (tmp_path / "b.mp4").write_bytes(b"second file!")
    client = make_client(db)
    folder_id = add_folder(client, tmp_path)
    scan(client, folder_id)
    os.rename(tmp_path / "a.mp4", tmp_path / "tmp.mp4")
    os.rename(tmp_path / "b.mp4", tmp_path / "a.mp4")
    os.rename(tmp_path / "tmp.mp4", tmp_path / "b.mp4")
    assert counts(scan(client, folder_id)) == {"new": 0, "moved": 2, "alreadyKnown": 0, "duplicateCopies": 0, "unreadable": 0}
    by_size = {r["size"]: r["path"] for r in db.query("SELECT path, size FROM tagging_files")}
    assert by_size == {10: str(tmp_path / "b.mp4"), 12: str(tmp_path / "a.mp4")}


def test_a_folder_removed_and_added_again_shows_its_pending_files_again(db, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"a")
    client = make_client(db)
    folder_id = add_folder(client, tmp_path)
    scan(client, folder_id)
    assert client.delete(f"/api/tagging/folders/{folder_id}").status_code == 204
    new_id = add_folder(client, tmp_path)
    assert counts(scan(client, new_id)) == {"new": 0, "moved": 0, "alreadyKnown": 1, "duplicateCopies": 0, "unreadable": 0}
    assert [f["pendingCount"] for f in client.get("/api/tagging/folders").json()] == [1]
    assert db.query("SELECT folder_id FROM tagging_files")[0]["folder_id"] == new_id


def test_a_scan_that_loses_a_race_to_register_a_file_treats_it_as_already_known(db, tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"a")
    files = FileRepository(db)
    folders = TaggingFolderRepository(db)
    folder = folders.add(str(tmp_path))
    FolderScanner(files, SystemClock()).scan(folder)

    class BlindOnce(FileRepository):
        """Its first lookup finds nothing, as if another scan registered the file just afterwards."""

        def __init__(self):
            self.blind = True

        def find(self, fingerprint):
            if self.blind:
                self.blind = False
                return None
            return files.find(fingerprint)

        def add(self, **kwargs):
            return files.add(**kwargs)

        def move(self, *args, **kwargs):
            return files.move(*args, **kwargs)

        def registered_in(self, *args, **kwargs):
            return files.registered_in(*args, **kwargs)

        def mark_missing(self, *args, **kwargs):
            return files.mark_missing(*args, **kwargs)

        def mark_found(self, *args, **kwargs):
            return files.mark_found(*args, **kwargs)

    result = FolderScanner(BlindOnce(), SystemClock()).scan(folder)
    assert counts_of(result) == {"new": 0, "moved": 0, "alreadyKnown": 1, "duplicateCopies": 0, "unreadable": 0}
    assert len(db.query("SELECT id FROM tagging_files")) == 1


def counts_of(result):
    return {"new": result.new, "moved": result.moved, "alreadyKnown": result.already_known, "duplicateCopies": result.duplicate_copies, "unreadable": result.unreadable}


def test_registered_files_survive_a_restart(tmp_path, monkeypatch):
    from collector_server.main import create_default_app

    folder = tmp_path / "videos"
    folder.mkdir()
    (folder / "a.mp4").write_bytes(b"a")
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    first = TestClient(create_default_app())
    folder_id = first.post("/api/tagging/folders", json={"path": str(folder)}).json()["id"]
    assert first.post(f"/api/tagging/folders/{folder_id}/scan").json()["new"] == 1
    restarted = TestClient(create_default_app())
    assert restarted.get("/api/tagging/folders").json()[0]["pendingCount"] == 1
