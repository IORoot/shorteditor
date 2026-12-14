import os

import pytest

from collector_server.production.final_copy import final_video_path, remove_batch_copies
from collector_server.production.runner import PassRunner
from collector_server.production.stage_api import StageStep
from collector_server.shared.worker import LocalWorker, WorkerUnreachable
from collector_server.production.pieces import VideoData
from tests.production.helpers import FakeStage
from tests.production.test_runner import NOW, env_with
from tests.production.test_worker_waiting import Stage


class MacWorker(LocalWorker):
    """A local process standing in for the SSH worker. `tamper` changes what the file copy sends back."""

    def __init__(self, tamper=None, away_for_copy=False):
        super().__init__("mac")
        self.tamper, self.away_for_copy = tamper, away_for_copy

    def run(self, argv, on_line):
        copying = argv[:2] == ["python3", "-c"] and "data: " in argv[2] and "done: " in argv[2]
        if copying and self.away_for_copy:
            raise WorkerUnreachable("no address answered (mac: Connection refused)")
        if copying and self.tamper:
            return super().run(argv, lambda line: self.tamper(line, on_line))
        return super().run(argv, on_line)


def bound_env(db, tmp_path):
    env = env_with(db, tmp_path, Stage("first", tmp_path))
    env.nas = tmp_path / "nas"
    env.runner = PassRunner(env.batches, env.passes, env.logs, env.runner._registry, env.runner._pipelines, lambda: NOW, final_root=str(env.nas))
    batch = env.batches.create("Coach", str(env.inbox), None, [StageStep(key="first", settings={})], "mac", str(tmp_path / "out"), NOW)
    return env, env.passes.create(batch.id, NOW), batch


def test_the_final_video_is_in_the_nas_data_folder_when_the_batch_is_done(db, tmp_path):
    env, queued, batch = bound_env(db, tmp_path)
    env.runner.run(queued.id, MacWorker())
    done = env.passes.get(queued.id)
    assert done.status == "review" and done.error is None
    assert done.output.nas_path == final_video_path(str(env.nas), batch.id, done.number, "first.mp4")
    assert open(done.output.nas_path).read() == "video"
    assert os.path.getsize(done.output.nas_path) == done.output.size_bytes
    assert os.path.exists(done.output.path)  # the worker keeps its own copy


def test_a_copy_that_is_not_the_workers_size_leaves_the_batch_not_done(db, tmp_path):
    env, queued, batch = bound_env(db, tmp_path)
    env.runner.run(queued.id, MacWorker(tamper=lambda line, on_line: None if line.startswith("data: ") else on_line(line)))  # the data is lost on the way
    failed = env.passes.get(queued.id)
    assert failed.status == "failed" and "bytes" in failed.error
    assert failed.output is None
    assert not os.path.exists(final_video_path(str(env.nas), batch.id, failed.number, "first.mp4"))
    assert not [name for _, _, names in os.walk(env.nas) for name in names]  # no part-written file is left either
    assert os.path.exists(tmp_path / "first.mp4")  # the worker's copy stays


def test_a_worker_lost_during_the_copy_waits_and_the_copy_is_made_when_it_returns(db, tmp_path):
    env, queued, batch = bound_env(db, tmp_path)
    env.runner.run(queued.id, MacWorker(away_for_copy=True))
    waiting = env.passes.get(queued.id)
    assert (waiting.status, waiting.waiting_worker) == ("queued", "mac")
    env.runner.run(queued.id, MacWorker())
    done = env.passes.get(queued.id)
    assert done.status == "review" and open(done.output.nas_path).read() == "video"


def test_a_worker_lost_during_the_copy_does_not_render_again(db, tmp_path):
    env, queued, batch = bound_env(db, tmp_path)
    stage = env.runner._registry.get("first")
    env.runner.run(queued.id, MacWorker(away_for_copy=True))
    waiting = env.passes.get(queued.id)
    assert [(row.key, row.status) for row in waiting.stages] == [("first", "done")]  # the finished render is kept
    env.runner.run(queued.id, MacWorker())
    assert stage.calls == 1
    assert env.passes.get(queued.id).status == "review"


class SeesNas(FakeStage):
    """An export stage that records the copy on the NAS it is handed."""

    export = True

    def __init__(self):
        super().__init__("export", "Export", {"video": "video"}, "last")
        self.seen = None

    def run(self, data, settings, ctx):
        self.seen = (data.nas_path, data.nas_path is not None and os.path.exists(data.nas_path))
        return data


def test_the_copy_is_on_the_nas_before_an_export_stage_runs(db, tmp_path):
    env = env_with(db, tmp_path, Stage("first", tmp_path), SeesNas())
    env.nas = tmp_path / "nas"
    env.runner = PassRunner(env.batches, env.passes, env.logs, env.runner._registry, env.runner._pipelines, lambda: NOW, final_root=str(env.nas))
    batch = env.batches.create("Coach", str(env.inbox), None, [StageStep(key="first", settings={}), StageStep(key="export", settings={})], "mac", str(tmp_path / "out"), NOW)
    queued = env.passes.create(batch.id, NOW)
    env.runner.run(queued.id, MacWorker())
    export = env.runner._registry.get("export")
    assert export.seen == (final_video_path(str(env.nas), batch.id, queued.number, "first.mp4"), True)
    assert env.passes.get(queued.id).status == "approved"


def test_a_worker_batch_without_a_nas_folder_fails_instead_of_finishing(db, tmp_path):
    env, queued, batch = bound_env(db, tmp_path)
    env.runner._final_root = None
    env.runner.run(queued.id, MacWorker())
    failed = env.passes.get(queued.id)
    assert failed.status == "failed" and "NAS" in failed.error


def test_the_nas_copy_goes_when_the_batch_is_deleted(tmp_path):
    kept = final_video_path(str(tmp_path), 7, 1, "out.mp4")
    other = final_video_path(str(tmp_path), 8, 1, "out.mp4")
    for path in (kept, other):
        os.makedirs(os.path.dirname(path))
        open(path, "w").write("x")
    remove_batch_copies(str(tmp_path), 7)
    assert not os.path.exists(kept) and os.path.exists(other)
