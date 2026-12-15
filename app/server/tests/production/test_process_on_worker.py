import os

import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.output_paths import output_paths
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.runner import PassRunner, files_on_worker, renders_on_worker
from collector_server.production.schema import ensure_schema
from collector_server.production.stage_api import StageStep
from collector_server.shared.ffmpeg import _binary
from collector_server.shared.worker import TransferError, WorkerUnreachable
from tests.production.helpers import FFMPEG, FakePipelines, make_clip, requires_ffmpeg
from tests.production.test_ssh_worker import fake_ssh, make_worker  # noqa: F401  (fake_ssh is a fixture)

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


@requires_ffmpeg
def test_a_worker_that_drops_during_the_copy_in_fails_the_card_clearly(env):
    two_clips(env)
    def dropped(local_path, remote_path, expected_size):
        raise WorkerUnreachable("the connection to up.example was lost")

    env.worker.send_raw = dropped
    failed = env.run(env.queue(settings=SMALL))
    assert failed.status == "failed"
    assert "dropped while" in failed.error and "run it again" in failed.error
    assert not os.path.exists(env.card_scratch(failed))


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
