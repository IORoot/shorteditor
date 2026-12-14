import sqlite3

import pytest
from fastapi.testclient import TestClient

from collector_server.main import create_default_app
from tests.helpers import make_ssh_key_pem as make_pem
from tests.production.test_ssh_worker import fake_ssh  # noqa: F401  (a fixture: the stand-in ssh that "up.example" answers through)

SHARED = "/api/settings/ssh-key"
WORKERS = "/api/production/workers"
SECRET = "test-only-secret-for-the-encryption"
MAC = {"name": "Studio Mac", "addresses": ["up.example"], "sshUser": "andy", "port": 22, "ffmpegPath": "/usr/bin/true", "ffprobePath": "/usr/bin/true"}


def body_line(pem):
    return pem.strip().splitlines()[2]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    monkeypatch.delenv("SHORT_EDITOR_SSH_KEY", raising=False)
    monkeypatch.setenv("SHORT_EDITOR_SECRET", SECRET)
    return tmp_path


@pytest.fixture
def client(home):
    return TestClient(create_default_app())


def add_worker(client, **changes):
    response = client.post(WORKERS, json={**MAC, **changes})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def key_url(worker_id):
    return f"{SHARED}/workers/{worker_id}"


def test_a_worker_starts_without_a_key_of_its_own(client):
    worker_id = add_worker(client)
    assert client.get(f"{SHARED}/workers").json() == [{"workerId": worker_id, "keySet": False, "keyType": None, "fingerprint": None, "error": None}]


def test_a_workers_own_key_is_reported_by_type_and_fingerprint_and_never_returned(client):
    worker_id = add_worker(client)
    pem = make_pem()
    responses = [client.put(key_url(worker_id), json={"key": pem}), client.get(f"{SHARED}/workers"), client.get(WORKERS)]
    [entry] = responses[1].json()
    assert entry["keySet"] is True and entry["keyType"] == "ssh-ed25519" and entry["fingerprint"].startswith("SHA256:")
    for response in responses:
        assert body_line(pem) not in response.text and pem.strip() not in response.text


def test_a_workers_own_key_is_stored_encrypted_and_not_in_the_shared_key(client, home):
    worker_id = add_worker(client)
    pem = make_pem()
    client.put(key_url(worker_id), json={"key": pem})
    with sqlite3.connect(home / "app.db") as conn:
        stored = dict(conn.execute("SELECT key, value FROM app_settings").fetchall())
    assert body_line(pem) not in stored[f"ssh_key:{worker_id}"]
    assert "ssh_key" not in stored
    assert client.get(SHARED).json()["source"] == "none"


def test_removing_a_workers_own_key_clears_it(client):
    worker_id = add_worker(client)
    client.put(key_url(worker_id), json={"key": make_pem()})
    assert client.delete(key_url(worker_id)).json()["keySet"] is False
    assert client.get(f"{SHARED}/workers").json()[0]["keySet"] is False


def test_a_key_cannot_be_set_for_this_computer_or_an_unknown_worker(client):
    assert client.put(key_url("local"), json={"key": make_pem()}).status_code in (404, 422)
    assert client.put(key_url("nobody"), json={"key": make_pem()}).status_code in (404, 422)


def test_text_that_is_not_a_key_is_refused_for_a_worker(client):
    worker_id = add_worker(client)
    response = client.put(key_url(worker_id), json={"key": "hello there"})
    assert response.status_code == 422 and "hello there" not in response.text


def test_pasting_a_workers_key_needs_the_secret(client, monkeypatch):
    worker_id = add_worker(client)
    monkeypatch.delenv("SHORT_EDITOR_SECRET")
    response = client.put(key_url(worker_id), json={"key": make_pem()})
    assert response.status_code == 422 and "SHORT_EDITOR_SECRET" in response.json()["detail"]


def test_the_connection_check_uses_the_workers_own_key_and_other_workers_use_the_shared_key(client, fake_ssh):
    own, shared = make_pem(), make_pem()
    first, second = add_worker(client), add_worker(client, name="Other Mac")
    client.put(SHARED, json={"key": shared})
    client.put(key_url(first), json={"key": own})
    client.post(f"{WORKERS}/{first}/check")
    assert set(fake_ssh.key_texts()) == {own.strip() + "\n"}
    client.post(f"{WORKERS}/{second}/check")
    assert fake_ssh.key_texts()[-1] == shared.strip() + "\n"


def test_a_worker_with_its_own_key_is_checked_even_when_there_is_no_shared_key(client, fake_ssh):
    worker_id = add_worker(client)
    client.put(key_url(worker_id), json={"key": make_pem()})
    assert client.post(f"{WORKERS}/{worker_id}/check").json()["result"] != "key_refused"
    assert fake_ssh.calls()


def test_the_export_leaves_out_workers_own_keys_and_import_keeps_the_ones_from_before(client, home, tmp_path, monkeypatch):
    worker_id = add_worker(client)
    pem = make_pem()
    client.put(key_url(worker_id), json={"key": pem})
    data = client.get("/api/settings/backup/export").content
    exported = tmp_path / "export.db"
    exported.write_bytes(data)
    with sqlite3.connect(exported) as conn:
        assert conn.execute("SELECT key FROM app_settings WHERE key LIKE 'ssh_key%'").fetchall() == []
    assert body_line(pem).encode() not in data
    assert client.post("/api/settings/backup/import", content=data, headers={"Content-Type": "application/octet-stream"}).status_code == 200
    with sqlite3.connect(home / "app.db") as conn:
        assert conn.execute("SELECT 1 FROM app_settings WHERE key = ?", (f"ssh_key:{worker_id}",)).fetchall() != []
