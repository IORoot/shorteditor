import os
import time

import pytest

from collector_server.shared.clock import SystemClock
from collector_server.tagging import scanner
from collector_server.tagging.file_repository import FileRepository, TaggingStamp
from collector_server.tagging.folder_repository import TaggingFolderRepository
from collector_server.tagging.proposal_store import FileProposal
from collector_server.tagging.proxy_cache import ProxyCache
from collector_server.tagging.scanner import FolderScanner
from collector_server.tagging.tag_repository import TagRepository

from .support import make_client, register

API = "/api/tagging"
STAMP = TaggingStamp(engine="e", model="m", vocabulary_version=1, input_settings={}, tagged_at="t")


def add_folder(client, path) -> int:
    return client.post(f"{API}/folders", json={"path": str(path)}).json()["id"]


def scan(client, folder_id) -> dict:
    response = client.post(f"{API}/folders/{folder_id}/scan")
    assert response.status_code == 200, response.text
    return response.json()


def files_of(client, **query) -> list[dict]:
    return client.get(f"{API}/files", params=query).json()["files"]


def by_name(client, **query) -> dict[str, dict]:
    return {f["name"]: f for f in files_of(client, **query)}


def folder_row(client, folder_id) -> dict:
    return next(f for f in client.get(f"{API}/folders").json() if f["id"] == folder_id)


def tag_in_db(db, name: str, tag_names: list[str], *, queued: list[str] = ()) -> int:
    """Tag the registered file with this file name with these tags, as a tagging attempt would."""
    tags = TagRepository(db)
    ids = {n: tags.create(n).id for n in [*tag_names, *queued]}
    file_id = db.query("SELECT id FROM tagging_files WHERE path LIKE ?", (f"%/{name}",))[0]["id"]
    FileRepository(db).replace_tags(
        file_id, applied=[(ids[n], 0.9) for n in tag_names], queued=[(ids[n], 0.3) for n in queued], stamp=STAMP,
        proposals=[FileProposal(name="proposed-thing", confidence=0.7, suggested_tag_id=None)],
    )
    return file_id


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "videos"
    path.mkdir()
    return path


# ---- becoming missing ----------------------------------------------------------------------------------------------


def test_a_file_that_is_deleted_is_marked_missing_and_keeps_its_tags(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    (folder / "b.mp4").write_bytes(b"bravo")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    tag_in_db(db, "a.mp4", ["balance"])
    os.remove(folder / "a.mp4")

    result = scan(client, folder_id)

    assert result["missing"] == 1
    files = by_name(client)
    assert (files["a.mp4"]["missing"], files["b.mp4"]["missing"]) == (True, False)
    assert files["a.mp4"]["status"] == "tagged"
    assert [t["name"] for t in files["a.mp4"]["tags"]] == ["balance"]
    assert db.query("SELECT COUNT(*) AS n FROM tagging_stamps")[0]["n"] == 1


def test_a_missing_file_keeps_its_pending_status(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    os.remove(folder / "a.mp4")
    scan(client, folder_id)
    assert by_name(client)["a.mp4"]["status"] == "pending"


def test_a_file_that_comes_back_at_its_path_is_no_longer_missing(db, folder):
    (folder / "keep.mp4").write_bytes(b"keeper")  # a folder left with nothing at all is reported empty and nothing is marked
    (folder / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    tag_in_db(db, "a.mp4", ["balance"])
    os.rename(folder / "a.mp4", folder.parent / "elsewhere.mp4")
    scan(client, folder_id)
    assert by_name(client)["a.mp4"]["missing"] is True
    os.rename(folder.parent / "elsewhere.mp4", folder / "a.mp4")

    result = scan(client, folder_id)

    assert result["foundAgain"] == 1 and result["new"] == 0
    assert by_name(client)["a.mp4"]["missing"] is False
    assert [t["name"] for t in by_name(client)["a.mp4"]["tags"]] == ["balance"]


def test_a_second_scan_of_a_file_that_is_still_missing_counts_it_only_once(db, folder):
    (folder / "keep.mp4").write_bytes(b"keeper")  # a folder left with nothing at all is reported empty and nothing is marked
    (folder / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    os.remove(folder / "a.mp4")
    assert scan(client, folder_id)["missing"] == 1
    assert scan(client, folder_id)["missing"] == 0
    assert folder_row(client, folder_id)["missingCount"] == 1


def test_a_renamed_file_keeps_its_record_and_tags_and_is_not_missing(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    file_id = tag_in_db(db, "a.mp4", ["balance"])
    os.rename(folder / "a.mp4", folder / "renamed.mp4")

    result = scan(client, folder_id)

    assert (result["moved"], result["missing"], result["new"]) == (1, 0, 0)
    files = by_name(client)
    assert list(files) == ["renamed.mp4"] and files["renamed.mp4"]["id"] == file_id
    assert files["renamed.mp4"]["missing"] is False and [t["name"] for t in files["renamed.mp4"]["tags"]] == ["balance"]


def test_a_file_that_moved_into_another_listed_folder_keeps_its_tags_whichever_folder_is_scanned_first(db, tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    (one / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    first, second = add_folder(client, one), add_folder(client, two)
    scan(client, first)
    scan(client, second)
    file_id = tag_in_db(db, "a.mp4", ["balance"])
    os.rename(one / "a.mp4", two / "a.mp4")

    scan(client, second)  # finds it in its new place
    scan(client, first)

    files = files_of(client)
    assert [(f["id"], f["folderId"], f["missing"]) for f in files] == [(file_id, second, False)]
    assert [t["name"] for t in files[0]["tags"]] == ["balance"]
    assert (folder_row(client, first)["missingCount"], folder_row(client, second)["missingCount"]) == (0, 0)


def test_a_file_moved_out_is_missing_until_the_folder_it_went_to_is_scanned(db, tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    (one / "a.mp4").write_bytes(b"alpha")
    (one / "keep.mp4").write_bytes(b"keeper")  # a folder left with nothing at all is reported empty and nothing is marked
    client = make_client(db)
    first, second = add_folder(client, one), add_folder(client, two)
    scan(client, first)
    file_id = tag_in_db(db, "a.mp4", ["balance"])
    os.rename(one / "a.mp4", two / "b.mp4")

    scan(client, first)
    assert folder_row(client, first)["missingCount"] == 1
    result = scan(client, second)  # the new path takes over the missing record
    assert (result["moved"], result["new"]) == (1, 0)

    files = [f for f in files_of(client) if f["name"] != "keep.mp4"]
    assert [(f["id"], f["name"], f["folderId"], f["missing"]) for f in files] == [(file_id, "b.mp4", second, False)]
    assert [t["name"] for t in files[0]["tags"]] == ["balance"]
    assert (folder_row(client, first)["missingCount"], folder_row(client, second)["missingCount"]) == (0, 0)


def test_a_copy_left_behind_is_not_the_same_file_as_a_copy_elsewhere(db, tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    (one / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    first, second = add_folder(client, one), add_folder(client, two)
    scan(client, first)
    (two / "copy.mp4").write_bytes(b"alpha")

    result = scan(client, second)

    assert (result["duplicateCopies"], result["new"], result["moved"], result["missing"]) == (1, 0, 0, 0)
    assert [f["name"] for f in files_of(client)] == ["a.mp4"]
    scan(client, first)
    assert by_name(client)["a.mp4"]["missing"] is False


def test_a_copy_that_replaces_a_deleted_original_in_the_same_folder_is_a_move(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    (folder / "copy.mp4").write_bytes(b"alpha")
    os.remove(folder / "a.mp4")
    result = scan(client, folder_id)
    assert (result["moved"], result["missing"]) == (1, 0)


# ---- an empty folder -----------------------------------------------------------------------------------------------


def test_an_empty_folder_with_registered_files_marks_nothing_and_says_so(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    (folder / "b.mp4").write_bytes(b"bravo")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    os.remove(folder / "a.mp4")
    os.remove(folder / "b.mp4")  # for example the empty mount point of an unplugged drive

    result = scan(client, folder_id)

    assert (result["emptyFolder"], result["missing"], result["folderFound"]) == (True, 0, True)
    assert folder_row(client, folder_id)["missingCount"] == 0
    assert [f["missing"] for f in files_of(client)] == [False, False]


def test_the_same_folder_after_its_files_return_scans_normally(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    os.rename(folder / "a.mp4", folder.parent / "away.mp4")
    assert scan(client, folder_id)["emptyFolder"] is True
    os.rename(folder.parent / "away.mp4", folder / "a.mp4")
    (folder / "b.mp4").write_bytes(b"bravo")

    result = scan(client, folder_id)

    assert (result["emptyFolder"], result["new"], result["alreadyKnown"], result["missing"]) == (False, 1, 1, 0)
    os.remove(folder / "a.mp4")
    assert (scan(client, folder_id)["emptyFolder"], folder_row(client, folder_id)["missingCount"]) == (False, 1)


def test_a_folder_where_only_some_files_are_gone_still_marks_them(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    (folder / "b.mp4").write_bytes(b"bravo")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    os.remove(folder / "a.mp4")
    result = scan(client, folder_id)
    assert (result["emptyFolder"], result["missing"]) == (False, 1)


def test_a_folder_with_no_registered_files_and_no_media_scans_fine(db, folder):
    (folder / "notes.txt").write_text("hello")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    result = scan(client, folder_id)
    assert (result["emptyFolder"], result["new"], result["missing"]) == (False, 0, 0)


def test_a_folder_whose_registered_files_are_all_already_missing_is_not_reported_empty(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    os.remove(folder / "a.mp4")
    folder.rmdir()
    assert scan(client, folder_id)["folderFound"] is False  # a is marked missing
    folder.mkdir()
    result = scan(client, folder_id)
    assert (result["emptyFolder"], result["folderFound"], result["missing"]) == (False, True, 0)


# ---- a folder that cannot be listed -----------------------------------------------------------------------------------


def test_a_folder_that_has_gone_marks_all_its_files_missing_and_says_so(db, tmp_path):
    gone, kept = tmp_path / "gone", tmp_path / "kept"
    gone.mkdir()
    kept.mkdir()
    (gone / "a.mp4").write_bytes(b"alpha")
    (gone / "b.mp4").write_bytes(b"bravo")
    (kept / "c.mp4").write_bytes(b"charlie")
    client = make_client(db)
    gone_id, kept_id = add_folder(client, gone), add_folder(client, kept)
    scan(client, gone_id)
    scan(client, kept_id)
    tag_in_db(db, "a.mp4", ["balance"])
    os.remove(gone / "a.mp4")
    os.remove(gone / "b.mp4")
    gone.rmdir()

    result = scan(client, gone_id)

    assert (result["folderFound"], result["missing"]) == (False, 2)
    assert (folder_row(client, gone_id)["missingCount"], folder_row(client, kept_id)["missingCount"]) == (2, 0)
    assert folder_row(client, gone_id)["pendingCount"] == 0
    files = by_name(client)
    assert (files["a.mp4"]["missing"], files["b.mp4"]["missing"], files["c.mp4"]["missing"]) == (True, True, False)
    assert [t["name"] for t in files["a.mp4"]["tags"]] == ["balance"]


def test_a_folder_that_comes_back_clears_the_flags_of_the_files_in_it(db, tmp_path):
    drive = tmp_path / "drive"
    drive.mkdir()
    (drive / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, drive)
    scan(client, folder_id)
    os.rename(drive, tmp_path / "unplugged")
    assert scan(client, folder_id)["folderFound"] is False
    os.rename(tmp_path / "unplugged", drive)

    result = scan(client, folder_id)

    assert (result["folderFound"], result["foundAgain"], result["missing"]) == (True, 1, 0)
    assert by_name(client)["a.mp4"]["missing"] is False


def test_a_folder_path_that_is_now_a_file_counts_as_gone(db, tmp_path):
    path = tmp_path / "drive"
    path.mkdir()
    (path / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, path)
    scan(client, folder_id)
    os.remove(path / "a.mp4")
    path.rmdir()
    path.write_bytes(b"not a folder")
    assert (scan(client, folder_id)["folderFound"], folder_row(client, folder_id)["missingCount"]) == (False, 1)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any folder")
def test_a_folder_that_cannot_be_read_for_permission_marks_nothing_and_reports_the_error(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    folder.chmod(0o000)
    try:
        response = client.post(f"{API}/folders/{folder_id}/scan")
    finally:
        folder.chmod(0o755)
    assert response.status_code == 400
    assert "could not be read" in response.json()["detail"] and "nothing was marked missing" in response.json()["detail"]
    assert folder_row(client, folder_id)["missingCount"] == 0


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read any folder")
def test_a_subfolder_that_cannot_be_read_marks_nothing_and_the_scan_says_so(db, folder):
    (folder / "locked").mkdir()
    (folder / "locked" / "a.mp4").write_bytes(b"alpha")
    (folder / "b.mp4").write_bytes(b"bravo")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    os.remove(folder / "b.mp4")
    (folder / "locked").chmod(0o000)
    try:
        result = scan(client, folder_id)
    finally:
        (folder / "locked").chmod(0o755)
    assert (result["incomplete"], result["missing"]) == (True, 0)
    assert folder_row(client, folder_id)["missingCount"] == 0
    assert scan(client, folder_id)["missing"] == 1  # read again, b.mp4 is missing and a.mp4 is not


def test_a_scan_that_raises_marks_nothing(db, folder, monkeypatch):
    (folder / "a.mp4").write_bytes(b"alpha")
    files = FileRepository(db)
    folders = TaggingFolderRepository(db)
    listed = folders.add(str(folder))
    FolderScanner(files, SystemClock()).scan(listed)
    os.remove(folder / "a.mp4")
    (folder / "new.mp4").write_bytes(b"brand new")

    # an unreadable file is skipped, so make the failure something the scan does not swallow: the database failing
    monkeypatch.setattr(files, "add", lambda **kwargs: (_ for _ in ()).throw(RuntimeError("database fell over")))
    monkeypatch.setattr(scanner, "fingerprint", lambda path: "9-new")
    with pytest.raises(RuntimeError):
        FolderScanner(files, SystemClock()).scan(listed)
    assert db.query("SELECT COUNT(*) AS n FROM tagging_files WHERE missing = 1")[0]["n"] == 0


def test_a_scan_never_deletes_a_file_record_or_its_tags(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    tag_in_db(db, "a.mp4", ["balance"], queued=["rail"])
    os.remove(folder / "a.mp4")
    scan(client, folder_id)
    counts = {t: db.query(f"SELECT COUNT(*) AS n FROM {t}")[0]["n"] for t in ("tagging_files", "tagging_file_tags", "tagging_stamps", "tagging_proposals")}
    assert counts == {"tagging_files": 1, "tagging_file_tags": 2, "tagging_stamps": 1, "tagging_proposals": 1}


# ---- counts and the file list --------------------------------------------------------------------------------------


def test_the_folder_list_counts_missing_files_apart_from_pending_ones(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    (folder / "b.mp4").write_bytes(b"bravo")
    (folder / "c.mp4").write_bytes(b"charlie")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    assert (folder_row(client, folder_id)["pendingCount"], folder_row(client, folder_id)["missingCount"]) == (3, 0)
    os.remove(folder / "a.mp4")
    scan(client, folder_id)
    assert (folder_row(client, folder_id)["pendingCount"], folder_row(client, folder_id)["missingCount"]) == (2, 1)


def test_the_file_list_can_show_only_missing_files_or_leave_them_out(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    (folder / "b.mp4").write_bytes(b"bravo")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    os.remove(folder / "a.mp4")
    scan(client, folder_id)
    assert sorted(by_name(client)) == ["a.mp4", "b.mp4"]
    assert list(by_name(client, missing="true")) == ["a.mp4"]
    assert list(by_name(client, missing="false")) == ["b.mp4"]


# ---- runs and tagging ----------------------------------------------------------------------------------------------


def test_missing_files_are_left_out_of_the_run_preview_and_snapshot_and_no_request_is_made_for_them(db, folder):
    (folder / "a.jpg").write_bytes(b"alpha")
    (folder / "b.jpg").write_bytes(b"bravo")
    tagged: list[int] = []
    client = make_client(db, tag=lambda file_id: tagged.append(file_id))
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    os.remove(folder / "a.jpg")
    scan(client, folder_id)

    assert client.get(f"{API}/runs/preview").json()["files"] == 1
    run = client.post(f"{API}/runs").json()
    assert run["total"] == 1
    while client.app.state.runs.step():
        pass
    assert len(tagged) == 1 and tagged != [by_name(client)["a.jpg"]["id"]]


def test_a_run_with_only_missing_files_has_nothing_to_tag(db, folder):
    (folder / "keep.mp4").write_bytes(b"keeper")  # a folder left with nothing at all is reported empty and nothing is marked
    (folder / "a.jpg").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    os.remove(folder / "a.jpg")
    scan(client, folder_id)
    db.execute("UPDATE tagging_files SET missing = 1 WHERE path LIKE '%keep.mp4'")  # every file missing, whatever the folder holds
    assert client.get(f"{API}/runs/preview").json()["files"] == 0
    assert client.post(f"{API}/runs").status_code == 400


def test_tagging_one_missing_file_is_refused_and_sends_nothing(db, folder):
    from .support import FakeSend

    (folder / "keep.jpg").write_bytes(b"keeper")  # a folder left with nothing at all is reported empty and nothing is marked
    (folder / "a.jpg").write_bytes(b"alpha")
    send = FakeSend()
    client = make_client(db, send)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    file_id = by_name(client)["a.jpg"]["id"]
    os.remove(folder / "a.jpg")
    scan(client, folder_id)

    response = client.post(f"{API}/files/{file_id}/tag")

    assert response.status_code == 409
    assert response.json()["detail"] == "That file is missing"
    assert send.calls == []


# ---- clearing ------------------------------------------------------------------------------------------------------


def clear_setup(db, tmp_path):
    """Two folders, each with a file that will go missing and one that stays. The missing ones are tagged, queued, proposed, stamped and in a run."""
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    for folder, names in ((one, ["gone1.mp4", "keep1.mp4"]), (two, ["gone2.mp4", "keep2.mp4"])):
        for name in names:
            (folder / name).write_bytes(name.encode())
    proxies = tmp_path / "proxies"
    client = make_client(db, proxy_folder=proxies)
    first, second = add_folder(client, one), add_folder(client, two)
    scan(client, first)
    scan(client, second)
    ids = {n: tag_in_db(db, n, [f"tag-{n[:-4]}"], queued=[f"q-{n[:-4]}"]) for n in ("gone1.mp4", "keep1.mp4", "gone2.mp4", "keep2.mp4")}
    return client, one, two, first, second, ids, proxies


def test_clearing_removes_the_missing_records_and_everything_attached_to_them_but_nothing_else(db, tmp_path):
    client, one, two, first, second, ids, proxies = clear_setup(db, tmp_path)
    db.execute("INSERT INTO tagging_runs (id, status, created_at) VALUES (1, 'finished', 't') ON CONFLICT DO NOTHING")
    for name, fid in ids.items():
        db.execute("INSERT OR REPLACE INTO tagging_run_items (run_id, file_id, state) VALUES (1, ?, 'done')", (fid,))
        fingerprint = db.query("SELECT fingerprint FROM tagging_files WHERE id = ?", (fid,))[0]["fingerprint"]
        for quality in ("low", "medium", "high"):
            proxy = ProxyCache(str(proxies), db).path_for(fingerprint, quality)
            os.makedirs(proxies, exist_ok=True)
            open(proxy, "wb").write(b"proxy")
    os.remove(one / "gone1.mp4")
    os.remove(two / "gone2.mp4")
    scan(client, first)
    scan(client, second)
    on_disk = sorted(os.listdir(proxies))

    response = client.delete(f"{API}/files/missing")

    assert response.status_code == 200 and response.json() == {"removed": 2}
    assert sorted(by_name(client)) == ["keep1.mp4", "keep2.mp4"]
    gone_ids = [ids["gone1.mp4"], ids["gone2.mp4"]]
    for table in ("tagging_file_tags", "tagging_stamps", "tagging_proposals", "tagging_run_items"):
        assert db.query(f"SELECT COUNT(*) AS n FROM {table} WHERE file_id IN (?, ?)", gone_ids)[0]["n"] == 0
        assert db.query(f"SELECT COUNT(*) AS n FROM {table} WHERE file_id IN (?, ?)", [ids["keep1.mp4"], ids["keep2.mp4"]])[0]["n"] > 0
    assert len(os.listdir(proxies)) == len(on_disk) - 6  # three qualities of two proxies
    assert (one / "keep1.mp4").exists() and (two / "keep2.mp4").exists()
    assert client.delete(f"{API}/files/missing").json() == {"removed": 0}


def test_clearing_one_folder_leaves_the_missing_files_of_another(db, tmp_path):
    client, one, two, first, second, ids, proxies = clear_setup(db, tmp_path)
    os.remove(one / "gone1.mp4")
    os.remove(two / "gone2.mp4")
    scan(client, first)
    scan(client, second)

    assert client.delete(f"{API}/files/missing", params={"folderId": first}).json() == {"removed": 1}
    assert sorted(by_name(client)) == ["gone2.mp4", "keep1.mp4", "keep2.mp4"]
    assert folder_row(client, second)["missingCount"] == 1


def test_clearing_never_removes_a_file_that_is_not_missing_or_touches_the_disk(db, folder):
    (folder / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    assert client.delete(f"{API}/files/missing").json() == {"removed": 0}
    assert list(by_name(client)) == ["a.mp4"] and (folder / "a.mp4").exists()


def test_clearing_works_when_the_proxy_cannot_be_removed(db, tmp_path, monkeypatch):
    client, one, two, first, second, ids, proxies = clear_setup(db, tmp_path)
    os.remove(one / "gone1.mp4")
    scan(client, first)

    def refuse(path):
        raise PermissionError(path)

    monkeypatch.setattr(os, "unlink", refuse)
    assert client.delete(f"{API}/files/missing").json() == {"removed": 1}


def test_the_missing_count_covers_every_missing_file_including_those_of_a_removed_folder(db, tmp_path):
    client, one, two, first, second, ids, proxies = clear_setup(db, tmp_path)
    assert client.get(f"{API}/files/missing/count").json() == {"count": 0}
    os.remove(one / "gone1.mp4")
    os.remove(two / "gone2.mp4")
    scan(client, first)
    scan(client, second)
    assert client.get(f"{API}/files/missing/count").json() == {"count": 2}
    assert client.delete(f"{API}/folders/{first}").status_code == 204
    assert folder_row(client, second)["missingCount"] == 1
    assert client.get(f"{API}/files/missing/count").json() == {"count": 2}  # the clear would remove both
    assert client.delete(f"{API}/files/missing").json() == {"removed": 2}
    assert client.get(f"{API}/files/missing/count").json() == {"count": 0}


def test_the_count_route_is_not_taken_for_a_file_id(db):
    client = make_client(db)
    response = client.get(f"{API}/files/missing/count")
    assert response.status_code == 200 and response.json() == {"count": 0}


def test_the_clear_route_is_not_taken_for_a_file_id(db):
    client = make_client(db)
    assert client.delete(f"{API}/files/missing").status_code == 200
    assert client.get(f"{API}/files/missing").status_code in (404, 405)


def test_clearing_is_all_or_nothing(db, folder, monkeypatch):
    (folder / "keep.mp4").write_bytes(b"keeper")  # a folder left with nothing at all is reported empty and nothing is marked
    (folder / "a.mp4").write_bytes(b"alpha")
    client = make_client(db)
    folder_id = add_folder(client, folder)
    scan(client, folder_id)
    tag_in_db(db, "a.mp4", ["balance"])
    os.remove(folder / "a.mp4")
    scan(client, folder_id)
    db.execute("CREATE TRIGGER stop_it BEFORE DELETE ON tagging_files BEGIN SELECT RAISE(ABORT, 'no'); END")
    with pytest.raises(Exception):
        client.delete(f"{API}/files/missing")
    assert db.query("SELECT COUNT(*) AS n FROM tagging_file_tags")[0]["n"] == 1
    assert db.query("SELECT COUNT(*) AS n FROM tagging_stamps")[0]["n"] == 1


# ---- an old database -----------------------------------------------------------------------------------------------


def test_a_database_made_before_missing_files_gets_the_column_and_keeps_its_files(tmp_path):
    from collector_server.shared.database import Database

    path = str(tmp_path / "old.db")
    old = Database(path)
    old.execute(
        "CREATE TABLE tagging_files (id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL UNIQUE, path TEXT NOT NULL, folder_id INTEGER NOT NULL, "
        "size INTEGER NOT NULL, kind TEXT NOT NULL, first_seen_at TEXT NOT NULL, status TEXT NOT NULL)"
    )
    old.execute("INSERT INTO tagging_files (fingerprint, path, folder_id, size, kind, first_seen_at, status) VALUES ('f', '/x/a.mp4', 1, 1, 'video', 't', 'tagged')")
    old.close()
    reopened = Database(path)
    files = FileRepository(reopened)
    assert files.get(1).missing is False and files.get(1).status == "tagged"
    reopened.close()


# ---- scale ---------------------------------------------------------------------------------------------------------


def test_five_thousand_missing_files_are_marked_in_a_handful_of_statements(db, folder):
    for index in range(5000):
        (folder / f"clip-{index:04d}.mp4").write_bytes(f"clip {index}".encode())
    files = FileRepository(db)
    listed = TaggingFolderRepository(db).add(str(folder))
    (folder / "keep.mp4").write_bytes(b"keeper")  # a folder left with nothing at all is reported empty and nothing is marked
    scan_folder = FolderScanner(files, SystemClock())
    assert scan_folder.scan(listed).new == 5001
    for index in range(5000):
        os.remove(folder / f"clip-{index:04d}.mp4")
    statements: list[str] = []
    db._conn.set_trace_callback(statements.append)

    started = time.monotonic()
    result = scan_folder.scan(listed)
    elapsed = time.monotonic() - started
    db._conn.set_trace_callback(None)

    assert result.missing == 5000
    marking = [s for s in statements if "missing" in s.lower() and s.lstrip().upper().startswith("UPDATE")]
    assert len(marking) <= 3 and len(statements) <= 12
    assert elapsed < 5
    # coming back: all 5000 are found again, and their flags cleared in a handful of statements
    for index in range(5000):
        (folder / f"clip-{index:04d}.mp4").write_bytes(f"clip {index}".encode())
    statements.clear()
    db._conn.set_trace_callback(statements.append)
    back = scan_folder.scan(listed)
    db._conn.set_trace_callback(None)
    assert back.found_again == 5000
    assert len([s for s in statements if s.lstrip().upper().startswith("UPDATE")]) <= 3
