import os

import pytest

from collector_server.production.output_paths import output_paths
from collector_server.production.pieces import VideoData
from collector_server.shared.worker import LocalWorker, WorkerUnreachable
from tests.production.helpers import FakeStage, requires_ffmpeg
from tests.production.test_runner import env_with, two_clips, env  # noqa: F401 - the runner's test environment


class AwayWorker:
    """Stands in for an SSH worker that has gone: anything sent to it cannot be reached."""

    id = "mac"

    def run(self, argv, on_line):
        raise WorkerUnreachable("no address answered (mac: Connection refused)")


class Stage(FakeStage):
    """Makes a video. With away set, it fails the way a stage does when its SSH worker cannot be reached."""

    def __init__(self, key, folder, away=None):
        super().__init__(key, key.title(), {"none": "video", "video": "video"})
        self.folder, self.away, self.calls = folder, away, 0

    def run(self, data, settings, ctx):
        self.calls += 1
        if self.away is not None and self.away["on"]:
            raise WorkerUnreachable("no address answered (mac: Connection refused)")
        path = self.folder / f"{self.key}.mp4"
        path.write_text("video")
        return VideoData(path=str(path), duration=1, size_bytes=5)


def test_a_worker_lost_mid_run_puts_the_card_back_to_wait_and_reruns_only_the_failed_stage(db, tmp_path):
    away = {"on": True}  # the worker goes away after the first stage has run on it
    first, second = Stage("first", tmp_path, away=None), Stage("second", tmp_path, away=away)
    env = env_with(db, tmp_path, first, second)
    queued = env.queue(keys=["first", "second"])
    env.runner.run(queued.id, LocalWorker("mac"))
    waiting = env.passes.get(queued.id)
    assert (waiting.status, waiting.waiting_worker, waiting.resume_at, waiting.error) == ("queued", "mac", 1, None)
    assert [(row.key, row.status) for row in waiting.stages] == [("first", "done")]

    away["on"] = False  # the worker is back: the queue starts the card again, from the stage that failed
    assert env.run(queued).status == "review"
    assert first.calls == 1 and second.calls == 2
    assert env.passes.get(queued.id).waiting_worker is None


@requires_ffmpeg
def test_scanning_the_folder_stays_on_the_nas_when_the_worker_is_away(env):  # noqa: F811
    two_clips(env)
    queued = env.queue(keys=["scan_folder", "join_pieces"])
    env.runner.run(queued.id, AwayWorker())  # only the join is sent to the worker
    waiting = env.passes.get(queued.id)
    assert waiting.status == "queued" and waiting.waiting_worker == "mac"
    assert [(row.key, row.status) for row in waiting.stages] == [("scan_folder", "done"), ("apply_trims", "done")]  # the join, sent to the worker, is what waits


class Leftovers(Stage):
    """Records what is in its work folder when it starts, to show whether an earlier, interrupted try left files there."""

    def __init__(self, key, folder, seen):
        super().__init__(key, folder)
        self.seen = seen

    def run(self, data, settings, ctx):
        if not (self.away and self.away["on"]):
            self.seen.append(sorted(os.listdir(ctx.work_dir)))
        return super().run(data, settings, ctx)


def test_the_interrupted_stage_restarts_without_its_partly_written_files(db, tmp_path):
    away = {"on": True}
    seen: list[list[str]] = []
    first, second = Stage("first", tmp_path), Leftovers("second", tmp_path, seen)
    second.away = away
    env = env_with(db, tmp_path, first, second)
    queued = env.queue(keys=["first", "second"])
    env.runner.run(queued.id, LocalWorker("mac"))
    batch = env.batches.get(env.passes.get(queued.id).batch_id)
    _, work_dir = output_paths(batch, queued.id, queued.number)
    os.makedirs(work_dir, exist_ok=True)  # the worker was away, so the half-made file it left could not be removed
    with open(os.path.join(work_dir, "half-made.mp4"), "w") as partial:
        partial.write("partial")

    away["on"] = False
    assert env.run(queued).status == "review"
    assert seen == [[]]  # the restarted stage began with an empty work folder
    assert first.calls == 1  # the finished stage was not run again
