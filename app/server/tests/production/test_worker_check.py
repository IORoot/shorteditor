import sys

import pytest
from fastapi.testclient import TestClient

from collector_server.main import create_default_app
from collector_server.shared.worker import WorkerUnreachable
from tests.helpers import make_ssh_key_pem as make_pem
from tests.production.test_ssh_worker import fake_ssh, make_worker  # noqa: F401 - the stand-in ssh program fixture

WORKERS = "/api/production/workers"


@pytest.fixture
def client(tmp_path, monkeypatch, fake_ssh):  # noqa: F811
    monkeypatch.setenv("SHORT_EDITOR_DB", str(tmp_path / "app.db"))
    monkeypatch.setenv("SHORT_EDITOR_SSH_KEY", make_pem())
    monkeypatch.setenv("FAKE_SSH_HOST_KEY", "key-1")
    return TestClient(create_default_app())


def program(tmp_path, name, body="echo 'ffmpeg version 7.0'\n"):
    path = tmp_path / "remote" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    return str(path)


def add_mac(client, tmp_path, addresses=("up.example",), ffmpeg=None, ffprobe=None):
    response = client.post(WORKERS, json={
        "name": "Studio Mac", "addresses": list(addresses), "sshUser": "andy", "port": 22,
        "ffmpegPath": ffmpeg or program(tmp_path, "ffmpeg"), "ffprobePath": ffprobe or program(tmp_path, "ffprobe"),
    })
    assert response.status_code == 201, response.text
    return response.json()


def check(client, worker_id):
    response = client.post(f"{WORKERS}/{worker_id}/check")
    assert response.status_code == 200, response.text
    return response.json()


def saved(client, worker_id):
    return next(worker for worker in client.get(WORKERS).json() if worker["id"] == worker_id)


def test_a_check_reports_ok_with_the_first_address_that_answers(client, tmp_path, fake_ssh):
    fake_ssh.down("lan.example")
    mac = add_mac(client, tmp_path, addresses=["lan.example", "tailnet.example"])
    result = check(client, mac["id"])
    assert (result["result"], result["address"]) == ("ok", "tailnet.example")
    assert result["checkedAt"]


def test_a_check_stores_the_last_address_time_and_result_on_the_worker(client, tmp_path, fake_ssh):
    fake_ssh.down("lan.example")
    mac = add_mac(client, tmp_path, addresses=["lan.example", "tailnet.example"])
    result = check(client, mac["id"])
    record = saved(client, mac["id"])
    assert (record["lastAddress"], record["lastCheckResult"], record["lastCheckedAt"]) == ("tailnet.example", "ok", result["checkedAt"])


def test_a_check_with_no_address_answering_is_unreachable(client, tmp_path, fake_ssh):
    fake_ssh.down("up.example")
    mac = add_mac(client, tmp_path)
    result = check(client, mac["id"])
    assert (result["result"], result["address"]) == ("unreachable", None)
    assert saved(client, mac["id"])["lastCheckResult"] == "unreachable"


def test_a_check_with_the_key_refused_says_so(client, tmp_path, fake_ssh, monkeypatch):
    monkeypatch.setenv("FAKE_SSH_KEY_REFUSED", "1")
    mac = add_mac(client, tmp_path)
    assert check(client, mac["id"])["result"] == "key_refused"


def test_a_check_with_no_key_source_says_so_without_calling_ssh(client, tmp_path, fake_ssh, monkeypatch):
    monkeypatch.delenv("SHORT_EDITOR_SSH_KEY")
    mac = add_mac(client, tmp_path)
    result = check(client, mac["id"])
    assert result["result"] == "key_refused" and "No SSH key" in result["message"]
    assert fake_ssh.calls() == []


def test_a_check_with_ffmpeg_missing_says_which_program_it_was(client, tmp_path):
    mac = add_mac(client, tmp_path, ffmpeg="/nowhere/ffmpeg")
    result = check(client, mac["id"])
    assert result["result"] == "program_not_found" and "ffmpeg" in result["message"]


def test_a_check_with_ffprobe_missing_says_which_program_it_was(client, tmp_path):
    mac = add_mac(client, tmp_path, ffprobe="/nowhere/ffprobe")
    result = check(client, mac["id"])
    assert result["result"] == "program_not_found" and "ffprobe" in result["message"]


def test_the_first_check_records_the_host_key_and_a_changed_key_is_refused_after_it(client, tmp_path, fake_ssh, monkeypatch):
    mac = add_mac(client, tmp_path)
    assert check(client, mac["id"])["result"] == "ok"
    monkeypatch.setenv("FAKE_SSH_HOST_KEY", "key-2")
    assert check(client, mac["id"])["result"] == "host_key_changed"
    assert saved(client, mac["id"])["lastCheckResult"] == "host_key_changed"


def test_a_normal_run_refuses_a_changed_host_key(client, tmp_path, fake_ssh, monkeypatch):
    mac = add_mac(client, tmp_path)
    check(client, mac["id"])
    known = tmp_path / "ssh_known_hosts"  # the file the app keeps beside its database
    assert known.exists()
    monkeypatch.setenv("FAKE_SSH_HOST_KEY", "key-2")
    with pytest.raises(WorkerUnreachable) as error:
        make_worker(known_hosts=str(known)).run([sys.executable, "-c", "pass"], lambda line: None)
    assert error.value.reason == "host_key_changed"


def test_a_normal_run_refuses_a_host_whose_key_was_never_recorded(fake_ssh, tmp_path):
    with pytest.raises(WorkerUnreachable) as error:
        make_worker(known_hosts=str(tmp_path / "never-checked")).run([sys.executable, "-c", "pass"], lambda line: None)
    assert error.value.reason == "host_key_changed"
