import pytest

from collector_server.shared.clock import SystemClock
from collector_server.collection.mover import UnavailableMover
from collector_server.collection.source_checker import LocalSourceChecker, SourceReachability
from tests.helpers import config_for
from tests.production.test_ssh_worker import fake_ssh, make_worker  # noqa: F401  (fake_ssh is a fixture)


@pytest.mark.full
@pytest.mark.full
def test_existing_directory_is_reachable(tmp_path):
    assert LocalSourceChecker().is_reachable(str(tmp_path))


def test_missing_path_and_files_are_unreachable(tmp_path):
    file = tmp_path / "file.txt"
    file.write_text("x")
    checker = LocalSourceChecker()
    assert not checker.is_reachable(str(tmp_path / "missing"))
    assert not checker.is_reachable(str(file))


@pytest.mark.full
@pytest.mark.full
def test_system_clock_is_timezone_aware():
    now = SystemClock("Europe/London").now()
    assert now.tzinfo is not None


@pytest.mark.full
@pytest.mark.full
def test_unavailable_mover_always_raises():
    with pytest.raises(NotImplementedError):
        UnavailableMover().move(None, 1, lambda _text: None)  # type: ignore[arg-type]


def reachability():
    return SourceReachability(lambda worker_id: make_worker())


def record_for(collectors, folder, tmp_path, **overrides):
    return collectors.add_with_config(config_for(folder, tmp_path / "out", **overrides))


def test_a_worker_source_is_reachable_when_its_worker_answers_even_if_the_path_is_not_on_this_computer(collectors, fake_ssh, tmp_path):
    record = record_for(collectors, "/only/on/the/worker", tmp_path, source_type="worker", worker_id="ssh-1")
    assert reachability().is_reachable(record)
    assert fake_ssh.calls()


def test_a_worker_source_is_unreachable_when_its_worker_does_not_answer(collectors, fake_ssh, tmp_path):
    record = record_for(collectors, tmp_path, tmp_path, source_type="worker", worker_id="ssh-1")
    fake_ssh.down("up.example")
    assert not reachability().is_reachable(record)


def test_a_worker_that_is_gone_from_settings_is_unreachable(collectors, tmp_path):
    def gone(worker_id):
        raise ValueError("That worker is not in Settings")

    record = record_for(collectors, tmp_path, tmp_path, source_type="worker", worker_id="ssh-1")
    assert not SourceReachability(gone).is_reachable(record)


def test_a_local_source_is_still_checked_on_this_computer(collectors, fake_ssh, tmp_path):
    assert reachability().is_reachable(record_for(collectors, tmp_path, tmp_path))
    assert not reachability().is_reachable(record_for(collectors, tmp_path / "missing", tmp_path))
    assert not fake_ssh.calls()
