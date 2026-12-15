import pytest
from fastapi.testclient import TestClient

from collector_server.main import create_default_app
from tests.production.test_ssh_worker import fake_ssh  # noqa: F401  (a fixture: the stand-in ssh that "up.example" answers through)

WORKERS = "/api/production/workers"
MAC = {
    "name": "Studio Mac",
    "addresses": ["192.168.1.20", "studio-mac.tailnet.example"],
    "sshUser": "andy",
    "port": 22,
    "ffmpegPath": "/opt/homebrew/bin/ffmpeg",
    "ffprobePath": "/opt/homebrew/bin/ffprobe",
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    return TestClient(create_default_app())


def add(client, **changes):
    response = client.post(WORKERS, json={**MAC, **changes})
    assert response.status_code == 201, response.text
    return response.json()


def listed_ids(client):
    return [worker["id"] for worker in client.get(WORKERS).json()]


def test_this_computer_is_always_listed_first(client):
    [only] = client.get(WORKERS).json()
    assert (only["id"], only["name"], only["kind"]) == ("local", "This computer", "local")


def test_an_added_ssh_worker_is_listed_after_this_computer(client):
    mac = add(client)
    assert mac["kind"] == "ssh" and mac["addresses"] == MAC["addresses"]
    assert listed_ids(client) == ["local", mac["id"]]


def test_the_api_returns_the_fields_the_user_set(client):
    mac = add(client)
    assert {key: mac[key] for key in ("name", "addresses", "sshUser", "port", "ffmpegPath", "ffprobePath")} == {
        key: MAC[key] for key in ("name", "addresses", "sshUser", "port", "ffmpegPath", "ffprobePath")
    }
    assert mac["lastAddress"] is None and mac["lastCheckedAt"] is None and mac["lastCheckResult"] is None


def test_a_worker_runs_two_process_on_worker_cards_at_once_by_default(client):
    mac = add(client)
    assert mac["concurrency"] == 2
    assert client.get(WORKERS).json()[1]["concurrency"] == 2


def test_the_concurrency_limit_can_be_changed_through_the_api(client):
    mac = add(client)
    response = client.put(f"{WORKERS}/{mac['id']}", json={**MAC, "concurrency": 4})
    assert response.status_code == 200
    assert response.json()["concurrency"] == 4
    assert client.get(WORKERS).json()[1]["concurrency"] == 4


def test_an_edit_changes_the_worker_in_place(client):
    mac = add(client)
    response = client.put(f"{WORKERS}/{mac['id']}", json={**MAC, "name": "Studio Mac mini", "addresses": ["10.0.0.9"], "port": 2222})
    assert response.status_code == 200
    changed = response.json()
    assert (changed["id"], changed["name"], changed["addresses"], changed["port"]) == (mac["id"], "Studio Mac mini", ["10.0.0.9"], 2222)
    assert listed_ids(client) == ["local", mac["id"]]


def test_reordering_changes_the_order_the_workers_are_listed_in(client):
    first, second = add(client, name="First"), add(client, name="Second")
    response = client.put(f"{WORKERS}/order", json={"ids": [second["id"], first["id"]]})
    assert response.status_code == 200
    assert listed_ids(client) == ["local", second["id"], first["id"]]


def test_reordering_must_name_every_ssh_worker_once(client):
    first, second = add(client, name="First"), add(client, name="Second")
    for ids in ([first["id"]], [first["id"], first["id"]], [first["id"], second["id"], "local"], [first["id"], "ghost"]):
        assert client.put(f"{WORKERS}/order", json={"ids": ids}).status_code == 422
    assert listed_ids(client) == ["local", first["id"], second["id"]]


def test_a_removed_worker_is_gone_and_is_no_longer_offered_under_run_on(client):
    mac = add(client)
    assert client.delete(f"{WORKERS}/{mac['id']}").status_code == 204
    assert listed_ids(client) == ["local"]
    offered = [worker["id"] for worker in client.get("/api/production/defaults").json()["workers"]]
    assert offered == ["local"]


def test_this_computer_cannot_be_removed_or_edited(client):
    assert client.delete(f"{WORKERS}/local").status_code == 409
    assert client.put(f"{WORKERS}/local", json=MAC).status_code == 409
    assert listed_ids(client) == ["local"]


def test_an_unknown_worker_is_not_found(client):
    assert client.delete(f"{WORKERS}/ghost").status_code == 404
    assert client.put(f"{WORKERS}/ghost", json=MAC).status_code == 404


@pytest.mark.parametrize(
    "changes",
    [
        {"name": "   "},
        {"name": "This computer"},
        {"addresses": []},
        {"addresses": ["-oProxyCommand=evil"]},
        {"addresses": ["mac with spaces"]},
        {"addresses": ["mac;rm"]},
        {"sshUser": ""},
        {"sshUser": "-andy"},
        {"sshUser": "andy smith"},
        {"port": 0},
        {"port": 70000},
        {"ffmpegPath": "ffmpeg"},
        {"ffmpegPath": "/opt/homebrew/bin/ffmpeg\n"},
        {"ffprobePath": ""},
        {"concurrency": 0},
        {"concurrency": 11},
    ],
)
def test_invalid_worker_settings_are_refused(client, changes):
    assert client.post(WORKERS, json={**MAC, **changes}).status_code == 422
    assert listed_ids(client) == ["local"]


def test_two_workers_cannot_share_a_name(client):
    add(client, name="Studio Mac")
    assert client.post(WORKERS, json={**MAC, "name": "studio mac"}).status_code == 422


def test_a_batch_can_be_pinned_to_an_added_worker(client, fake_ssh, tmp_path):  # noqa: F811
    mac = add(client, addresses=["up.example"])  # a batch's folders are checked on its worker when it is made, so the worker must answer
    (tmp_path / "ssh_known_hosts").write_text("up.example key-1\n")  # the host key an earlier Test connection recorded, beside the database
    folder = tmp_path / "in"
    folder.mkdir()
    body = {"name": "Coach", "inputFolder": str(folder), "pipelineId": 1, "runOn": mac["id"]}
    response = client.post("/api/production/batches", json=body)
    assert response.status_code == 201 and response.json()["runOn"] == mac["id"], response.text


def test_a_batch_cannot_be_pinned_to_a_removed_worker(client, tmp_path):
    mac = add(client)
    client.delete(f"{WORKERS}/{mac['id']}")
    folder = tmp_path / "in"
    folder.mkdir()
    body = {"name": "Coach", "inputFolder": str(folder), "pipelineId": 1, "runOn": mac["id"]}
    assert client.post("/api/production/batches", json=body).status_code == 422
