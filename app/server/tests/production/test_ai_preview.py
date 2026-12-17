import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.production.ai_preview import VideoFolderAllowance, preview_roots
from collector_server.production.api import build_router
from collector_server.production.models import Batch

VIDEO = bytes(range(256)) * 4  # 1024 bytes, so ranges have something to cut


@pytest.fixture
def folders(tmp_path):
    """Three allowed folders and one sibling that shares a name prefix with the input folder."""
    made = {name: tmp_path / name for name in ("clips", "reels", "browse", "clips2", "elsewhere")}
    for folder in made.values():
        folder.mkdir()
    (made["clips"] / "a.mp4").write_bytes(VIDEO)
    (made["reels"] / "out.MOV").write_bytes(VIDEO)
    (made["browse"] / "picked.mp4").write_bytes(VIDEO)
    (made["clips2"] / "twin.mp4").write_bytes(VIDEO)
    (made["elsewhere"] / "secret.mp4").write_bytes(VIDEO)
    (made["clips"] / "notes.txt").write_text("not a video")
    (made["clips"] / "folder.mp4").mkdir()
    return made


def client_for(roots, allowance=None):
    app = FastAPI()
    app.include_router(build_router(service=None, video_roots=lambda: roots, allowance=allowance))
    return TestClient(app)


def get(client, path, headers=None):
    return client.get("/api/production/ai-tests/video", params={"path": str(path)}, headers=headers)


def test_a_video_in_an_allowed_folder_is_streamed(folders):
    client = client_for([str(folders["clips"]), str(folders["reels"]), str(folders["browse"])])
    response = get(client, folders["clips"] / "a.mp4")
    assert response.status_code == 200
    assert response.content == VIDEO
    assert response.headers["content-type"] == "video/mp4"


def test_the_output_and_browse_folders_are_allowed_and_the_extension_is_case_blind(folders):
    client = client_for([str(folders["clips"]), str(folders["reels"]), str(folders["browse"])])
    assert get(client, folders["reels"] / "out.MOV").status_code == 200
    assert get(client, folders["browse"] / "picked.mp4").status_code == 200


def test_a_range_request_gets_the_bytes_asked_for_as_206(folders):
    client = client_for([str(folders["clips"])])
    response = get(client, folders["clips"] / "a.mp4", headers={"Range": "bytes=10-19"})
    assert response.status_code == 206
    assert response.content == VIDEO[10:20]
    assert response.headers["content-range"] == f"bytes 10-19/{len(VIDEO)}"


def test_a_folder_sharing_a_name_prefix_with_an_allowed_one_is_refused(folders):
    client = client_for([str(folders["clips"])])
    assert get(client, folders["clips2"] / "twin.mp4").status_code == 403


def test_a_video_outside_every_allowed_folder_is_refused(folders):
    client = client_for([str(folders["clips"])])
    assert get(client, folders["elsewhere"] / "secret.mp4").status_code == 403


def test_a_symlink_inside_an_allowed_folder_that_points_outside_is_refused(folders):
    link = folders["clips"] / "link.mp4"
    os.symlink(folders["elsewhere"] / "secret.mp4", link)
    client = client_for([str(folders["clips"])])
    assert get(client, link).status_code == 403


def test_only_mp4_and_mov_are_served(folders):
    client = client_for([str(folders["clips"])])
    assert get(client, folders["clips"] / "notes.txt").status_code == 403


def test_a_folder_or_a_missing_file_is_404_and_no_listing_is_returned(folders):
    client = client_for([str(folders["clips"])])
    assert get(client, folders["clips"] / "folder.mp4").status_code == 404
    assert get(client, folders["clips"]).status_code == 403  # a folder without a video suffix is refused, never listed
    assert get(client, folders["clips"] / "missing.mp4").status_code == 404


def test_a_relative_path_is_refused(folders):
    client = client_for([str(folders["clips"])])
    response = client.get("/api/production/ai-tests/video", params={"path": "a.mp4"})
    assert response.status_code == 403


def test_with_no_allowed_folders_every_video_is_refused(folders):
    client = client_for([])
    assert get(client, folders["clips"] / "a.mp4").status_code == 403


def test_the_allowed_folders_are_the_batch_input_and_output_folders_and_the_browse_root(folders):
    def batch(input_folder, output_root):
        return Batch(id=1, name="Coach", input_folder=str(input_folder), steps=[], output_root=str(output_root), created_at="x")

    roots = preview_roots([batch(folders["clips"], folders["reels"])], str(folders["browse"]))
    assert sorted(roots) == sorted(str(folders[name]) for name in ("clips", "reels", "browse"))


def allow(client, folder):
    return client.post("/api/production/ai-tests/allow", json={"folder": str(folder)})


def shared_client(folders, roots=()):
    """A client whose preview and picker share one allowance, as the production wiring does."""
    allowance = VideoFolderAllowance()
    return client_for(list(roots), allowance), allowance


def test_a_video_in_a_picked_folder_is_refused_until_the_folder_is_allowed(folders):
    client, _ = shared_client(folders, [str(folders["clips"])])
    assert get(client, folders["elsewhere"] / "secret.mp4").status_code == 403
    assert allow(client, folders["elsewhere"]).status_code == 200
    response = get(client, folders["elsewhere"] / "secret.mp4")
    assert response.status_code == 200
    assert response.content == VIDEO


def test_a_folder_that_was_never_recorded_is_still_refused(folders):
    client, _ = shared_client(folders, [str(folders["clips"])])
    assert allow(client, folders["browse"]).status_code == 200
    assert get(client, folders["elsewhere"] / "secret.mp4").status_code == 403


def test_only_the_newest_20_allowed_folders_are_served(tmp_path):
    client, _ = shared_client(tmp_path)
    folders = []
    for index in range(21):
        folder = tmp_path / f"f{index:02d}"
        folder.mkdir()
        (folder / "a.mp4").write_bytes(VIDEO)
        folders.append(folder)
    for folder in folders:
        assert allow(client, folder).status_code == 200
    assert get(client, folders[0] / "a.mp4").status_code == 403
    for folder in folders[1:]:
        assert get(client, folder / "a.mp4").status_code == 200


def test_allowing_a_folder_again_makes_it_the_newest(tmp_path):
    client, _ = shared_client(tmp_path)
    folders = []
    for index in range(20):
        folder = tmp_path / f"f{index:02d}"
        folder.mkdir()
        (folder / "a.mp4").write_bytes(VIDEO)
        folders.append(folder)
        allow(client, folder)
    assert allow(client, folders[0]).status_code == 200  # the oldest is picked again, so it is now the newest
    extra = tmp_path / "extra"
    extra.mkdir()
    (extra / "a.mp4").write_bytes(VIDEO)
    allow(client, extra)
    assert get(client, folders[0] / "a.mp4").status_code == 200
    assert get(client, folders[1] / "a.mp4").status_code == 403


def test_a_relative_folder_is_refused_with_400(folders):
    client, _ = shared_client(folders)
    response = client.post("/api/production/ai-tests/allow", json={"folder": "clips"})
    assert response.status_code == 400


def test_a_missing_folder_or_a_file_is_refused_with_404(folders):
    client, _ = shared_client(folders)
    assert allow(client, folders["elsewhere"] / "missing").status_code == 404
    assert allow(client, folders["clips"] / "a.mp4").status_code == 404


def test_the_containment_check_uses_the_realpath_with_an_allowed_folder(folders):
    client, _ = shared_client(folders)
    assert allow(client, folders["browse"]).status_code == 200
    assert get(client, folders["clips2"] / "twin.mp4").status_code == 403  # a name-prefix sibling is not inside
    link = folders["browse"] / "link.mp4"
    os.symlink(folders["elsewhere"] / "secret.mp4", link)
    assert get(client, link).status_code == 403  # a symlink inside the allowed folder that points outside is refused


def test_a_symlinked_folder_is_allowed_by_its_real_location(folders):
    client, _ = shared_client(folders)
    alias = folders["browse"] / "alias"
    os.symlink(folders["elsewhere"], alias)
    assert allow(client, alias).status_code == 200
    assert get(client, folders["elsewhere"] / "secret.mp4").status_code == 200
