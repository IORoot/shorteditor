import os
import time

import pytest

from collector_server.shared.worker import KEY_REFUSED, UNREACHABLE, WorkerUnreachable
from collector_server.shared.worker_listing import WorkerFolderMissing, list_folder
from tests.production.test_ssh_worker import fake_ssh, make_worker  # noqa: F401  (fake_ssh is a fixture)


@pytest.fixture
def folder(tmp_path):
    """The folder to list. tmp_path itself also holds the stand-in ssh's bin folder and log, so it is not listed."""
    path = tmp_path / "listed"
    path.mkdir()
    return path


def test_listing_a_path_returns_folders_and_files_with_size_and_modified_time(fake_ssh, folder):
    (folder / "sub").mkdir()
    clip = folder / "clip one.mp4"  # a space in the name must survive the remote shell
    clip.write_bytes(b"x" * 1234)
    os.utime(clip, (1_700_000_000, 1_700_000_000))
    listing = list_folder(make_worker(), str(folder))
    assert listing.folders == ["sub"]
    assert [(f.name, f.size, f.modified) for f in listing.files] == [("clip one.mp4", 1234, 1_700_000_000)]


def test_only_what_is_directly_inside_the_path_is_listed(fake_ssh, folder):
    (folder / "sub").mkdir()
    (folder / "sub" / "deep.mp4").write_bytes(b"x")
    listing = list_folder(make_worker(), str(folder))
    assert listing.folders == ["sub"] and listing.files == []


def test_an_empty_folder_lists_nothing(fake_ssh, folder):
    listing = list_folder(make_worker(), str(folder))
    assert listing.folders == [] and listing.files == []


def test_a_path_that_is_not_there_is_a_missing_folder_not_an_unreachable_worker(fake_ssh, tmp_path):
    with pytest.raises(WorkerFolderMissing):
        list_folder(make_worker(), str(tmp_path / "nope"))


def test_an_unreachable_worker_gives_the_unreachable_reason(fake_ssh, tmp_path):
    fake_ssh.down("up.example")
    with pytest.raises(WorkerUnreachable) as error:
        list_folder(make_worker(), str(tmp_path))
    assert error.value.reason == UNREACHABLE


def test_a_refused_key_gives_the_key_refused_reason(fake_ssh, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_SSH_KEY_REFUSED", "1")
    with pytest.raises(WorkerUnreachable) as error:
        list_folder(make_worker(), str(tmp_path))
    assert error.value.reason == KEY_REFUSED


def test_the_listing_gives_the_creation_time_apart_from_the_modified_time(fake_ssh, folder):
    clip = folder / "clip.mp4"
    clip.write_bytes(b"x")
    later = time.time() + 10 * 86_400  # modified well after it was made (an earlier time would also pull macOS's creation time back to it)
    os.utime(clip, (later, later))
    (file,) = list_folder(make_worker(), str(folder)).files
    assert file.modified == pytest.approx(later)
    assert abs(file.created - time.time()) < 86_400  # it was made just now
