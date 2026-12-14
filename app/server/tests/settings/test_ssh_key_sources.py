import base64
import hashlib
import sqlite3

import pytest
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient

from collector_server.main import create_default_app
from tests.helpers import make_passphrase_ssh_key_pem, make_ssh_key_pem

KEY_API = "/api/settings/ssh-key"
SECRET = "test-only-secret-for-the-encryption"


make_pem = make_ssh_key_pem


def fingerprint_of(pem):
    public = serialization.load_ssh_private_key(pem.encode(), password=None).public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    return "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(public.split()[1])).digest()).decode().rstrip("=")


def body_line(pem):
    """A line from the middle of the key: the part that must never come back anywhere."""
    return pem.strip().splitlines()[2]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    for name in ("SHORT_EDITOR_SSH_KEY", "SHORT_EDITOR_SECRET"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


@pytest.fixture
def client(home):
    return TestClient(create_default_app())


def with_secret(monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_SECRET", SECRET)


def test_with_no_key_anywhere_the_source_is_none(client):
    body = client.get(KEY_API).json()
    assert body["source"] == "none" and body["keyType"] is None and body["fingerprint"] is None


def test_a_pasted_key_is_described_by_its_type_and_fingerprint(client, monkeypatch):
    with_secret(monkeypatch)
    pem = make_pem()
    body = client.put(KEY_API, json={"key": pem}).json()
    assert (body["source"], body["keyType"], body["fingerprint"]) == ("pasted", "ssh-ed25519", fingerprint_of(pem))


def test_the_environment_wins_over_the_file_and_the_file_over_the_pasted_key(client, home, monkeypatch):
    with_secret(monkeypatch)
    pasted, from_file, from_env = make_pem(), make_pem(), make_pem()
    client.put(KEY_API, json={"key": pasted})
    (home / "ssh_key").write_text(from_file)
    monkeypatch.setenv("SHORT_EDITOR_SSH_KEY", from_env)
    assert client.get(KEY_API).json()["source"] == "environment"
    assert client.get(KEY_API).json()["fingerprint"] == fingerprint_of(from_env)
    monkeypatch.delenv("SHORT_EDITOR_SSH_KEY")
    assert client.get(KEY_API).json()["fingerprint"] == fingerprint_of(from_file)
    assert client.get(KEY_API).json()["source"] == "file"
    (home / "ssh_key").unlink()
    assert client.get(KEY_API).json()["source"] == "pasted"


def test_a_pasted_key_never_comes_back_in_any_response(client, monkeypatch):
    with_secret(monkeypatch)
    pem = make_pem()
    responses = [client.put(KEY_API, json={"key": pem}), client.get(KEY_API), client.delete(KEY_API), client.get(KEY_API)]
    for response in responses:
        assert body_line(pem) not in response.text and pem.strip() not in response.text


def test_the_pasted_key_is_stored_encrypted(client, home, monkeypatch):
    with_secret(monkeypatch)
    pem = make_pem()
    client.put(KEY_API, json={"key": pem})
    with sqlite3.connect(home / "app.db") as conn:
        [(stored,)] = conn.execute("SELECT value FROM app_settings WHERE key = 'ssh_key'").fetchall()
    assert stored and body_line(pem) not in stored


def test_pasting_is_refused_without_the_secret_and_the_page_is_told_why(client, home):
    response = client.put(KEY_API, json={"key": make_pem()})
    assert response.status_code == 422 and "SHORT_EDITOR_SECRET" in response.json()["detail"]
    assert "SHORT_EDITOR_SECRET" in client.get(KEY_API).json()["pasteBlocked"]
    with sqlite3.connect(home / "app.db") as conn:
        assert conn.execute("SELECT 1 FROM app_settings WHERE key = 'ssh_key'").fetchall() == []


def test_a_pasted_key_that_cannot_be_read_with_the_current_secret_is_reported_not_used(client, monkeypatch):
    monkeypatch.setenv("SHORT_EDITOR_SECRET", "the-first-secret")
    client.put(KEY_API, json={"key": make_pem()})
    monkeypatch.setenv("SHORT_EDITOR_SECRET", "a-different-secret")
    body = client.get(KEY_API).json()
    assert body["source"] == "pasted" and body["fingerprint"] is None and "SHORT_EDITOR_SECRET" in body["error"]


def test_text_that_is_not_a_key_is_refused(client, monkeypatch):
    with_secret(monkeypatch)
    response = client.put(KEY_API, json={"key": "hello there"})
    assert response.status_code == 422
    assert "hello there" not in response.text


def test_a_key_with_a_passphrase_is_refused_with_the_reason(client, monkeypatch):
    with_secret(monkeypatch)
    response = client.put(KEY_API, json={"key": make_passphrase_ssh_key_pem()})
    assert response.status_code == 422 and "passphrase" in response.json()["detail"]


def test_removing_the_pasted_key_leaves_none_when_no_other_source_is_set(client, monkeypatch):
    with_secret(monkeypatch)
    client.put(KEY_API, json={"key": make_pem()})
    body = client.delete(KEY_API).json()
    assert body["source"] == "none"


def test_a_pasted_key_is_replaced_by_pasting_another(client, monkeypatch):
    with_secret(monkeypatch)
    client.put(KEY_API, json={"key": make_pem()})
    second = make_pem()
    assert client.put(KEY_API, json={"key": second}).json()["fingerprint"] == fingerprint_of(second)


def test_the_key_is_not_in_a_backup_export(client, monkeypatch, home):
    with_secret(monkeypatch)
    client.put(KEY_API, json={"key": make_pem()})
    export = client.get("/api/settings/backup/export")
    assert export.status_code == 200
    exported = home / "exported.db"
    exported.write_bytes(export.content)
    with sqlite3.connect(exported) as conn:
        keys = {row[0] for row in conn.execute("SELECT key FROM app_settings")}
    assert "ssh_key" not in keys
