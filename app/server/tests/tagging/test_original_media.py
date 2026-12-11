from __future__ import annotations

import hashlib
import os

import pytest

from collector_server.tagging.file_repository import FileRepository
from collector_server.tagging.original_media import serve_original

from .support import make_client, register

API = "/api/tagging"
CONTENT = bytes(range(256)) * 40  # 10240 bytes, every byte value in turn, so a slice is easy to tell apart
SIZE = len(CONTENT)


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "media"
    path.mkdir()
    return path


def registered(db, folder, name, *, kind="video", content=CONTENT):
    (folder / name).write_bytes(content)
    return register(db, folder, name, kind=kind)


def url(file_id):
    return f"{API}/files/{file_id}/media"


def listing(folder):
    return sorted(p.name for p in folder.iterdir())


def digest_and_stamp(path):
    status = os.stat(path)
    return hashlib.sha256(path.read_bytes()).hexdigest(), status.st_mtime_ns


# ---- whole file and types ----------------------------------------------------------------------------------------------


def test_the_whole_file_is_served_with_200_its_type_and_byte_ranges_offered(db, folder):
    file_id = registered(db, folder, "clip.mp4")
    client = make_client(db)

    response = client.get(url(file_id))

    assert response.status_code == 200
    assert response.content == CONTENT
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-length"] == str(SIZE)
    assert response.headers["cache-control"] == "private, no-cache"
    assert response.headers["etag"]


def test_an_image_is_served_with_its_own_type(db, folder):
    file_id = registered(db, folder, "photo.jpg", kind="image")
    client = make_client(db)

    response = client.get(url(file_id))

    assert response.status_code == 200
    assert response.content == CONTENT
    assert response.headers["content-type"] == "image/jpeg"


# ---- byte ranges ------------------------------------------------------------------------------------------------------


def test_a_range_gets_206_with_exactly_those_bytes_and_its_content_range(db, folder):
    file_id = registered(db, folder, "clip.mp4")
    client = make_client(db)

    response = client.get(url(file_id), headers={"Range": "bytes=100-199"})

    assert response.status_code == 206
    assert response.content == CONTENT[100:200]
    assert response.headers["content-range"] == f"bytes 100-199/{SIZE}"
    assert response.headers["content-length"] == "100"
    assert response.headers["accept-ranges"] == "bytes"


def test_an_open_ended_range_and_a_suffix_range_give_the_right_bytes(db, folder):
    file_id = registered(db, folder, "clip.mp4")
    client = make_client(db)

    open_ended = client.get(url(file_id), headers={"Range": "bytes=10000-"})
    suffix = client.get(url(file_id), headers={"Range": "bytes=-50"})

    assert open_ended.status_code == 206
    assert open_ended.content == CONTENT[10000:]
    assert open_ended.headers["content-range"] == f"bytes 10000-{SIZE - 1}/{SIZE}"
    assert suffix.status_code == 206
    assert suffix.content == CONTENT[-50:]
    assert suffix.headers["content-range"] == f"bytes {SIZE - 50}-{SIZE - 1}/{SIZE}"


def test_an_end_past_the_file_is_cut_to_the_file(db, folder):
    file_id = registered(db, folder, "clip.mp4")
    client = make_client(db)

    response = client.get(url(file_id), headers={"Range": "bytes=10000-99999"})

    assert response.status_code == 206
    assert response.content == CONTENT[10000:]


def test_a_range_that_starts_past_the_end_gives_416(db, folder):
    file_id = registered(db, folder, "clip.mp4")
    client = make_client(db)

    response = client.get(url(file_id), headers={"Range": f"bytes={SIZE}-"})

    assert response.status_code == 416
    assert response.headers["content-range"] == f"bytes */{SIZE}"
    assert response.content == b""


@pytest.mark.parametrize("header", ["bytes=0-1,5-6", "items=0-1", "bytes=9-3", "bytes=abc"])
def test_a_range_header_that_is_not_one_satisfiable_range_is_ignored_and_the_whole_file_sent(db, folder, header):
    file_id = registered(db, folder, "clip.mp4")
    client = make_client(db)

    response = client.get(url(file_id), headers={"Range": header})

    assert response.status_code == 200
    assert response.content == CONTENT


# ---- what is not served -----------------------------------------------------------------------------------------------


def test_an_unknown_id_gives_404_and_no_bytes(db, folder):
    registered(db, folder, "clip.mp4")
    client = make_client(db)

    response = client.get(url(999999))

    assert response.status_code == 404
    assert CONTENT not in response.content


@pytest.mark.parametrize("how", ["flagged", "deleted"])
def test_a_missing_file_gives_404_and_no_bytes(db, folder, how):
    file_id = registered(db, folder, "clip.mp4")
    client = make_client(db)
    if how == "flagged":
        FileRepository(db).mark_missing([file_id])
    else:
        os.remove(folder / "clip.mp4")

    response = client.get(url(file_id))

    assert response.status_code == 404
    assert CONTENT not in response.content


def test_an_unreadable_file_gives_404(db, folder):
    file_id = registered(db, folder, "clip.mp4")
    os.chmod(folder / "clip.mp4", 0)
    try:
        if os.access(folder / "clip.mp4", os.R_OK):
            pytest.skip("running as a user who can read files without permission")
        response = make_client(db).get(url(file_id))
    finally:
        os.chmod(folder / "clip.mp4", 0o644)

    assert response.status_code == 404
    assert CONTENT not in response.content


def test_a_link_to_a_file_outside_the_folder_is_refused_and_its_target_is_not_read(db, folder, tmp_path):
    secret = tmp_path / "outside" / "secret.mp4"
    secret.parent.mkdir()
    secret.write_bytes(b"the secret target")
    os.symlink(secret, folder / "link.mp4")
    file_id = register(db, folder, "link.mp4", kind="video")
    client = make_client(db)

    response = client.get(url(file_id))

    assert response.status_code == 404
    assert b"the secret target" not in response.content
    assert secret.read_bytes() == b"the secret target"  # untouched


def test_a_link_inside_the_folder_is_refused_too(db, folder):
    (folder / "real.mp4").write_bytes(CONTENT)
    os.symlink(folder / "real.mp4", folder / "alias.mp4")
    file_id = register(db, folder, "alias.mp4", kind="video")
    client = make_client(db)

    response = client.get(url(file_id))

    assert response.status_code == 404
    assert CONTENT not in response.content


# ---- the request itself -----------------------------------------------------------------------------------------------


def test_the_original_keeps_its_bytes_and_modification_time_and_nothing_is_written_beside_it(db, folder):
    file_id = registered(db, folder, "clip.mp4")
    before = digest_and_stamp(folder / "clip.mp4")
    names_before = listing(folder)
    client = make_client(db)

    client.get(url(file_id))
    client.get(url(file_id), headers={"Range": "bytes=0-99"})
    client.get(url(file_id), headers={"Range": f"bytes={SIZE}-"})

    assert digest_and_stamp(folder / "clip.mp4") == before
    assert listing(folder) == names_before


def test_the_endpoint_takes_no_path_from_the_client(db, folder):
    file_id = registered(db, folder, "clip.mp4")
    client = make_client(db)

    response = client.get(url(file_id), params={"path": "/etc/hosts"})

    assert response.status_code == 200
    assert response.content == CONTENT


def test_the_etag_changes_when_the_file_changes(db, folder):
    file_id = registered(db, folder, "clip.mp4")
    client = make_client(db)
    first = client.get(url(file_id)).headers["etag"]
    (folder / "clip.mp4").write_bytes(CONTENT + b"more")

    second = client.get(url(file_id)).headers["etag"]

    assert second != first


# ---- links on the way to the file, and descriptors ---------------------------------------------------------------------


def test_a_folder_reached_through_a_link_is_refused_and_no_bytes_are_sent(db, tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "clip.mp4").write_bytes(CONTENT)
    linked = tmp_path / "linked"
    os.symlink(real, linked)
    file_id = register(db, linked, "clip.mp4", kind="video")

    response = make_client(db).get(url(file_id))

    assert response.status_code == 404
    assert CONTENT not in response.content


def test_a_file_in_a_nested_folder_without_links_is_served(db, tmp_path):
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    (nested / "clip.mp4").write_bytes(CONTENT)
    file_id = register(db, nested, "clip.mp4", kind="video")

    response = make_client(db).get(url(file_id))

    assert response.status_code == 200
    assert response.content == CONTENT


def open_descriptors() -> int:
    return len(os.listdir("/dev/fd"))


def test_requests_that_are_streamed_or_only_built_and_discarded_leave_no_descriptor_open(db, folder):
    file_id = registered(db, folder, "clip.mp4")
    file = FileRepository(db).get(file_id)
    client = make_client(db)
    before = open_descriptors()

    for _ in range(50):
        assert client.get(url(file_id)).content == CONTENT
    streamed = open_descriptors()

    for _ in range(50):
        serve_original(file, None)  # built, and never streamed
    built = open_descriptors()

    assert streamed <= before
    assert built <= streamed
