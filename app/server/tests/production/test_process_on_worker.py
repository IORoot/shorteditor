import os
import sys
import threading
import time
from pathlib import Path

import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.output_paths import output_paths
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.runner import PassRunner, files_on_worker, renders_on_worker
from collector_server.production.schema import ensure_schema
from collector_server.production.stage_api import StageStep
import collector_server.shared.worker as worker_module
from collector_server.shared.ffmpeg import _binary
from collector_server.shared.worker import TransferError, WorkerUnreachable
from tests.production.helpers import FFMPEG, FakePipelines, make_clip, requires_ffmpeg
from tests.production.test_ssh_worker import DROP_FETCH_SCRIPT, DROP_SEND_SCRIPT, dropped, fake_ssh, make_worker  # noqa: F401  (fake_ssh is a fixture)

NOW = "2026-12-15T10:00:00+00:00"
JOIN = ["scan_folder", "order_clips", "limit_length", "join_pieces", "render_output"]
SMALL = {"join_pieces": {"width": 160, "height": 284}, "render_output": {"maxSizeMb": 5}}


class Env:
    """A NAS folder tree (input and output) and a worker that is this computer's own disk, reached through the ssh stand-in."""

    def __init__(self, db, tmp_path, worker):
        ensure_schema(db)
        self.batches, self.passes, self.logs = BatchRepository(db), PassRepository(db), LogRepository(db)
        self.runner = PassRunner(self.batches, self.passes, self.logs, build_registry(), FakePipelines(), lambda: NOW,
                                 worker_scratch=str(tmp_path / "scratch"))
        self.worker = worker
        self.inbox = tmp_path / "in"
        self.inbox.mkdir()
        self.out = tmp_path / "out"
        self.scratch = tmp_path / "scratch"

    def queue(self, keys=JOIN, settings=None, name="Coach Saturdays", folder=None):
        settings = settings or {}
        steps = [StageStep(key=k, settings=settings.get(k, {})) for k in keys]
        batch = self.batches.create(name, str(self.inbox), None, steps, self.worker.id, str(self.out), NOW, mode="process_on_worker")
        card = self.passes.create(batch.id, NOW, folder=folder or "")
        return card

    def run(self, queued):
        self.runner.run(queued.id, self.worker)
        return self.passes.get(queued.id)

    def card_scratch(self, queued):
        return self.scratch / str(queued.batch_id) / str(queued.id)


def two_clips(env, seconds=2):
    make_clip(env.inbox / "a.mp4", seconds=seconds)
    make_clip(env.inbox / "b.mp4", seconds=seconds, audio=False)


def worker_for(fake_ssh):  # noqa: F811 - the fixture is passed in
    return make_worker(ffmpeg_path=FFMPEG, ffprobe_path=_binary("ffprobe"))


@pytest.fixture
def env(db, tmp_path, fake_ssh):  # noqa: F811
    return Env(db, tmp_path, worker_for(fake_ssh))


def sabotage_send(worker, corrupt):
    """After each clip is sent, the copy on the worker is made the wrong size when `corrupt(remote_path)` says so."""
    original = worker.send_raw

    def send_raw(local_path, remote_path, expected_size):
        original(local_path, remote_path, expected_size)
        if corrupt(remote_path):
            with open(remote_path, "ab") as file:
                file.write(b"!")

    worker.send_raw = send_raw


def sabotage_fetch(worker, times):
    """The first `times` final copies come back the wrong size; later ones are whole."""
    original = worker.fetch_raw
    count = {"fetches": 0}

    def fetch_raw(remote_path, local_path, expected_size):
        original(remote_path, local_path, expected_size)
        count["fetches"] += 1
        if count["fetches"] <= times:
            with open(local_path, "ab") as file:
                file.write(b"!")

    worker.fetch_raw = fetch_raw
    return count


@requires_ffmpeg
def test_a_card_copies_its_clips_in_renders_on_the_worker_copies_only_the_output_out_and_cleans_up(env, fake_ssh):  # noqa: F811
    two_clips(env)
    queued = env.queue(settings=SMALL)
    done = env.run(queued)

    assert done.status == "review" and done.error is None
    batch = env.batches.get(queued.batch_id)
    folder, _ = output_paths(batch, done.id, done.number)
    assert done.output.path == os.path.join(folder, "output.mp4")  # the NAS output folder, in the usual layout
    assert os.path.getsize(done.output.path) == done.output.size_bytes
    assert sorted(os.listdir(folder)) == [".short-editor-pass", "output.mp4"]  # the final video only, no copies of the intermediates
    assert sorted(os.listdir(env.inbox)) == ["a.mp4", "b.mp4"]  # the NAS clips are untouched
    assert not os.path.exists(env.card_scratch(done))  # the worker's clips and intermediates are deleted after the copy back
    commands = [" ".join(call) for call in fake_ssh.calls()]
    assert any("/input/a.mp4" in command for command in commands)  # the whole clips were copied to the worker
    assert any("/input/b.mp4" in command for command in commands)


@requires_ffmpeg
def test_a_clip_copied_in_the_wrong_size_is_removed_and_sent_again(env):
    two_clips(env)
    copies = {}

    def first_copy_of_a_is_wrong(remote):
        copies[remote] = copies.get(remote, 0) + 1
        return remote.endswith("a.mp4") and copies[remote] == 1

    sabotage_send(env.worker, first_copy_of_a_is_wrong)
    done = env.run(env.queue(settings=SMALL))
    assert done.status == "review" and done.error is None
    assert [count for remote, count in copies.items() if remote.endswith("a.mp4")] == [2]  # the first copy was removed and sent again


@requires_ffmpeg
def test_a_clip_that_never_copies_whole_fails_the_card_and_renders_nothing(env):
    two_clips(env)
    sabotage_send(env.worker, lambda remote: remote.endswith("a.mp4"))
    failed = env.run(env.queue(settings=SMALL))
    assert failed.status == "failed"
    assert "a.mp4 could not be copied to the worker" in failed.error
    assert failed.output is None
    assert not os.path.exists(env.card_scratch(failed))  # the worker's copies are removed


@requires_ffmpeg
def test_a_final_video_copied_back_the_wrong_size_is_removed_and_copied_again(env):
    two_clips(env)
    fetches = sabotage_fetch(env.worker, times=1)
    done = env.run(env.queue(settings=SMALL))
    assert done.status == "review" and done.error is None
    assert fetches["fetches"] == 2  # the first copy back was removed and fetched again
    assert os.path.getsize(done.output.path) == done.output.size_bytes


@requires_ffmpeg
def test_a_final_video_that_never_copies_back_whole_fails_without_a_partial_file_on_the_nas(env):
    two_clips(env)

    def short(remote_path, local_path, expected_size):
        raise TransferError("the copy from the worker is 10 bytes")

    env.worker.fetch_raw = short
    failed = env.run(env.queue(settings=SMALL))
    assert failed.status == "failed" and "could not be copied to the NAS" in failed.error
    batch = env.batches.get(failed.batch_id)
    folder, _ = output_paths(batch, failed.id, failed.number)
    assert not os.path.exists(os.path.join(folder, "output.mp4")) and not os.path.exists(os.path.join(folder, "output.mp4.part"))
    assert not os.path.exists(env.card_scratch(failed))


def drop_the_first_copy_to(worker, fake_ssh, tmp_path, monkeypatch, suffix):
    """The first copy to a file whose remote path ends with `suffix` drops partway, as a stream does when the worker goes away.
    The worker then refuses logins until the returned flag file is removed. Returns the list of copies sent, in order."""
    flag = tmp_path / "worker-away"
    sent, real_send, real_script = [], worker.send_raw, worker_module.SEND_RAW_SCRIPT
    dropped_once = []

    def send_raw(local_path, remote_path, expected_size):
        sent.append(os.path.basename(remote_path))
        if not (remote_path.endswith(suffix) and not dropped_once):
            return real_send(local_path, remote_path, expected_size)
        dropped_once.append(True)
        monkeypatch.setattr(worker_module, "SEND_RAW_SCRIPT", DROP_SEND_SCRIPT.format(ending=dropped(flag)))
        monkeypatch.setenv("FAKE_SSH_DOWN_FLAG", str(flag))
        try:
            real_send(local_path, remote_path, expected_size)  # always raises: the stream drops
        finally:
            monkeypatch.setattr(worker_module, "SEND_RAW_SCRIPT", real_script)

    worker.send_raw = send_raw
    return flag, sent


def drop_the_first_copy_back(worker, fake_ssh, tmp_path, monkeypatch):
    """The first copy of the final video from the worker drops partway, and the worker then refuses logins until the flag is removed."""
    flag = tmp_path / "worker-away"
    real_fetch, real_script = worker.fetch_raw, worker_module.FETCH_RAW_SCRIPT
    dropped_once = []

    def fetch_raw(remote_path, local_path, expected_size):
        if dropped_once:
            return real_fetch(remote_path, local_path, expected_size)
        dropped_once.append(True)
        monkeypatch.setattr(worker_module, "FETCH_RAW_SCRIPT", DROP_FETCH_SCRIPT.format(ending=dropped(flag)))
        monkeypatch.setenv("FAKE_SSH_DOWN_FLAG", str(flag))
        try:
            real_fetch(remote_path, local_path, expected_size)  # always raises: the stream drops
        finally:
            monkeypatch.setattr(worker_module, "FETCH_RAW_SCRIPT", real_script)

    worker.fetch_raw = fetch_raw
    return flag


def partial_files_under(folder):
    """The names of the partial copies left under a folder."""
    found = []
    for _, _, names in os.walk(folder):
        found += [name for name in names if name.endswith(".part")]
    return found


@requires_ffmpeg
def test_a_worker_that_drops_during_the_copy_in_makes_the_card_wait_with_a_message(env, fake_ssh, tmp_path, monkeypatch):  # noqa: F811
    two_clips(env)
    drop_the_first_copy_to(env.worker, fake_ssh, tmp_path, monkeypatch, "b.mp4")
    waiting = env.run(env.queue(settings=SMALL))
    assert waiting.status == "queued" and waiting.error is None
    assert waiting.waiting_worker == env.worker.id
    assert any("Waiting for the worker" in line and "b.mp4" in line for line in env.logs.for_pass(waiting.id, "pipeline"))
    assert partial_files_under(env.out) == [] and sorted(os.listdir(env.inbox)) == ["a.mp4", "b.mp4"]  # no partial file on the NAS


@requires_ffmpeg
def test_a_copy_in_that_drops_restarts_from_the_beginning_when_the_worker_returns(env, fake_ssh, tmp_path, monkeypatch):  # noqa: F811
    two_clips(env)
    flag, sent = drop_the_first_copy_to(env.worker, fake_ssh, tmp_path, monkeypatch, "b.mp4")
    queued = env.queue(settings=SMALL)
    assert env.run(queued).status == "queued"
    sent_before_return = len(sent)

    flag.unlink()  # the worker is back
    done = env.run(queued)
    assert done.status == "review" and done.error is None
    assert sorted(sent[sent_before_return:]) == ["a.mp4", "b.mp4"]  # every clip is copied again, from the beginning
    assert os.path.getsize(done.output.path) == done.output.size_bytes
    assert partial_files_under(env.scratch) == []  # no partial copy is left on the worker
    assert not os.path.exists(env.card_scratch(done))


@requires_ffmpeg
def test_a_worker_that_drops_during_the_copy_back_makes_the_card_wait_with_no_partial_file_on_the_nas(env, fake_ssh, tmp_path, monkeypatch):  # noqa: F811
    two_clips(env)
    flag = drop_the_first_copy_back(env.worker, fake_ssh, tmp_path, monkeypatch)
    queued = env.queue(settings=SMALL)
    waiting = env.run(queued)
    assert waiting.status == "queued" and waiting.error is None
    assert waiting.waiting_worker == env.worker.id
    assert any("Waiting for the worker" in line for line in env.logs.for_pass(waiting.id, "pipeline"))
    assert partial_files_under(env.out) == [] and not any("output.mp4" in names for _, _, names in os.walk(env.out))  # neither the video nor its partial copy is on the NAS


@requires_ffmpeg
def test_a_copy_back_that_drops_restarts_from_the_beginning_when_the_worker_returns(env, fake_ssh, tmp_path, monkeypatch):  # noqa: F811
    two_clips(env)
    flag = drop_the_first_copy_back(env.worker, fake_ssh, tmp_path, monkeypatch)
    queued = env.queue(settings=SMALL)
    assert env.run(queued).status == "queued"

    flag.unlink()  # the worker is back: the card renders again from its first clip
    done = env.run(queued)
    assert done.status == "review" and done.error is None
    assert os.path.getsize(done.output.path) == done.output.size_bytes
    assert partial_files_under(env.out) == []  # the video is whole and no partial copy is left
    assert not os.path.exists(env.card_scratch(done))


def test_a_worker_that_is_away_before_the_copy_makes_the_card_wait(env, fake_ssh):  # noqa: F811
    two_clips(env)
    fake_ssh.down("up.example")
    waiting = env.run(env.queue(settings=SMALL))
    assert waiting.status == "queued" and waiting.error is None
    assert waiting.waiting_worker == env.worker.id
    assert not os.path.exists(env.card_scratch(waiting))


def test_files_stay_on_the_nas_for_a_process_on_worker_batch_and_only_rendering_is_on_the_worker(env):
    batch = env.batches.get(env.queue().batch_id)
    assert files_on_worker(batch) is False
    assert renders_on_worker(batch) is True


def test_a_normal_worker_batch_still_keeps_its_files_on_the_worker(env):
    steps = [StageStep(key=k) for k in JOIN]
    normal = env.batches.create("Normal", str(env.inbox), None, steps, env.worker.id, str(env.out), NOW)
    assert files_on_worker(normal) is True and renders_on_worker(normal) is True


def remote_commands(fake_ssh):  # noqa: F811
    return [" ".join(call) for call in fake_ssh.calls()]


@requires_ffmpeg
def test_a_card_copies_and_renders_in_its_workers_work_folder(env, fake_ssh, tmp_path):  # noqa: F811
    two_clips(env)
    env.worker.work_folder = str(tmp_path / "fast disk")
    queued = env.queue(settings=SMALL)
    done = env.run(queued)

    assert done.status == "review" and done.error is None
    assert done.work_folder == str(tmp_path / "fast disk")
    assert any(f"{tmp_path}/fast disk/{queued.batch_id}/{queued.id}/input/a.mp4" in command for command in remote_commands(fake_ssh))
    assert not env.card_scratch(done).exists()  # nothing went to the runner's own default
    assert not (tmp_path / "fast disk" / str(queued.batch_id) / str(queued.id)).exists()  # removed after the copy back


def test_a_card_on_a_worker_with_a_relative_work_folder_fails_and_copies_nothing(env, fake_ssh):  # noqa: F811
    env.worker.work_folder = "scratch/here"
    (env.inbox / "a.mp4").write_bytes(b"x")
    failed = env.run(env.queue())
    assert failed.status == "failed" and "starting with /" in failed.error
    assert not any("input/a.mp4" in command for command in remote_commands(fake_ssh))


@pytest.mark.parametrize("action", ["stopped", "deleted"])
def test_stopping_or_deleting_a_card_kills_what_it_is_running_on_the_worker(env, monkeypatch, action):
    card = env.queue()

    def slow(data, settings, ctx):
        act = (lambda: env.passes.delete(card.id)) if action == "deleted" else (lambda: env.passes.update(card.id, status="stopped"))
        threading.Timer(0.3, act).start()
        env.worker.run([sys.executable, "-c", "import time; time.sleep(30)"], lambda line: None)

    monkeypatch.setattr(env.runner._registry.get("scan_folder"), "run", slow)
    started = time.monotonic()
    after = env.run(card)

    assert time.monotonic() - started < 10
    if action == "stopped":
        assert after.status == "stopped" and after.error is None and after.stages == []
    else:
        assert after is None
    assert not env.card_scratch(card).exists()


def test_a_card_records_how_long_its_copies_to_the_worker_and_back_took(env):
    two_clips(env)
    done = env.run(env.queue())
    assert done.status == "review"
    assert set(done.copy_times) == {"to", "back"} and all(copy.finished_at for copy in done.copy_times.values())
