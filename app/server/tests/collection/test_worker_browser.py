import pytest
from fastapi.testclient import TestClient

from collector_server.collection.api import create_app
from collector_server.collection.service import CollectorService
from collector_server.collection.worker_browser import WorkerFolderBrowser
from collector_server.shared.errors import NotFoundError
from tests.production.test_ssh_worker import fake_ssh, make_worker  # noqa: F401  (fake_ssh is a fixture)


@pytest.fixture
def client(collectors, runs, clock, fake_ssh):
    def worker_for(worker_id):
        if worker_id != "ssh-mac":
            raise NotFoundError(f"There is no worker called {worker_id}")
        return make_worker()

    service = CollectorService(collectors, runs, clock)
    return TestClient(create_app(service, worker_browser=WorkerFolderBrowser(worker_for)))


def browse(client, path=None, worker="ssh-mac"):
    return client.get(f"/api/workers/{worker}/fs/browse", params={"path": path} if path else {})


def test_a_worker_folder_lists_its_visible_subfolders_sorted_with_a_parent(client, tmp_path):
    folder = tmp_path / "browsed"  # tmp_path also holds the stand-in ssh's own bin folder, so browse a folder of its own
    folder.mkdir()
    for name in ("beta", "Alpha", ".hidden"):
        (folder / name).mkdir()
    (folder / "clip.mp4").write_bytes(b"x")
    body = browse(client, str(folder)).json()
    assert body["path"] == str(folder)
    assert body["parent"] == str(tmp_path)
    assert [(e["name"], e["path"]) for e in body["entries"]] == [("Alpha", f"{folder}/Alpha"), ("beta", f"{folder}/beta")]


def test_the_root_of_a_worker_has_no_parent_and_is_where_browsing_starts(client):
    body = browse(client).json()
    assert body["path"] == "/" and body["parent"] is None


def test_an_unreachable_worker_says_worker_unreachable(client, fake_ssh, tmp_path):
    fake_ssh.down("up.example")
    response = browse(client, str(tmp_path))
    assert response.status_code == 502
    assert response.json()["detail"] == "worker unreachable"


def test_a_refused_key_is_told_apart_from_an_unreachable_worker(client, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_SSH_KEY_REFUSED", "1")
    response = browse(client, str(tmp_path))
    assert response.status_code == 502
    assert response.json()["detail"] == "worker refused the SSH key"


def test_a_folder_that_is_not_on_the_worker_is_not_found(client, tmp_path):
    assert browse(client, str(tmp_path / "nope")).status_code == 404


def test_a_relative_path_is_refused(client):
    assert browse(client, "relative/path").status_code == 422


def test_an_unknown_worker_is_not_found(client, tmp_path):
    assert browse(client, str(tmp_path), worker="ssh-gone").status_code == 404
