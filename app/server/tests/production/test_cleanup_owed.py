import os

from collector_server.production.cleanup import MemoryCleanups, StoredCleanups
from collector_server.production.output_paths import claim_root, output_paths
from collector_server.production.pieces import VideoData
from collector_server.production.queue import JobQueue
from collector_server.production.runner import PassRunner
from collector_server.production.schema import ensure_schema
from collector_server.production.stage_api import StageError, StageStep
from collector_server.shared.worker import LocalWorker, WorkerUnreachable
from collector_server.shared.worker_files import RemoteFiles
from tests.production.helpers import FakeStage
from tests.production.test_runner import NOW, env_with

ROOT_NAME = "out"


class FlakyWorker(LocalWorker):
    """A local process standing in for an SSH worker that can be away."""

    def __init__(self):
        super().__init__("mac")
        self.away = False

    def run(self, argv, on_line):
        if self.away:
            raise WorkerUnreachable("no address answered (mac: Connection refused)")
        return super().run(argv, on_line)


class LosesWorkerThenFails(FakeStage):
    """Leaves a part-written file in the work folder, loses the worker, then fails."""

    def __init__(self, worker):
        super().__init__("first", "First", {"none": "video"})
        self.worker = worker

    def run(self, data, settings, ctx):
        with open(os.path.join(ctx.work_dir, "half-made.mp4"), "w") as partial:
            partial.write("partial")
        self.worker.away = True
        raise StageError("boom")


def test_a_work_folder_that_cannot_be_removed_because_the_worker_is_away_is_owed_and_removed_when_it_returns(db, tmp_path):
    worker = FlakyWorker()
    ledger = MemoryCleanups()
    env = env_with(db, tmp_path, LosesWorkerThenFails(worker))
    env.runner = PassRunner(env.batches, env.passes, env.logs, env.runner._registry, env.runner._pipelines, lambda: NOW, final_root=str(tmp_path / "nas"), cleanups=ledger)
    batch = env.batches.create("Coach", str(env.inbox), None, [StageStep(key="first", settings={})], "mac", str(tmp_path / ROOT_NAME), NOW)
    card = env.passes.create(batch.id, NOW)
    env.runner.run(card.id, worker)
    _, work_dir = output_paths(batch, card.id, card.number)
    assert os.path.exists(work_dir)  # the worker was away, so the partial file is still there
    assert [item.path for item in ledger.owed("mac")] == [work_dir]  # and the cleanup is recorded as owed

    worker.away = False
    from collector_server.production.cleanup import settle_owed

    assert settle_owed(ledger, "mac", RemoteFiles(worker)) == 1
    assert not os.path.exists(work_dir) and ledger.owed("mac") == []


def test_a_cleanup_stays_owed_while_the_worker_is_still_away(tmp_path):
    from collector_server.production.cleanup import remove_or_owe, settle_owed

    worker = FlakyWorker()
    ledger = MemoryCleanups()
    claim_root(str(tmp_path))
    folder = tmp_path / "work"
    folder.mkdir()
    worker.away = True
    remove_or_owe(ledger, "mac", str(tmp_path), str(folder), RemoteFiles(worker), 1)
    assert settle_owed(ledger, "mac", RemoteFiles(worker)) == 0
    assert len(ledger.owed("mac")) == 1 and folder.exists()


def test_the_stored_ledger_keeps_a_cleanup_across_a_restart(db):
    ensure_schema(db)
    StoredCleanups(db).owe("mac", "/out", "/out/work", 1)
    StoredCleanups(db).owe("mac", "/out", "/out/work", 1)  # the same folder is owed once
    again = StoredCleanups(db)
    assert [(item.disk, item.path) for item in again.owed("mac")] == [("mac", "/out/work")]
    assert again.disks() == ["mac"]
    again.settled(again.owed("mac")[0].id)
    assert again.owed("mac") == []


def test_the_queue_removes_what_a_restart_left_on_a_worker_once_the_worker_answers(db, tmp_path):
    ensure_schema(db)
    from collector_server.production.repositories import BatchRepository, PassRepository

    worker, ledger = FlakyWorker(), MemoryCleanups()
    batches, passes = BatchRepository(db), PassRepository(db)
    queue = JobQueue(passes, batches, object(), {"mac": worker}, lambda: NOW, cleanups=ledger)
    batch = batches.create("B", "/in", None, [StageStep(key="scan_folder")], "mac", str(tmp_path / ROOT_NAME), NOW)
    stuck = passes.create(batch.id, NOW)
    claim_root(str(tmp_path / ROOT_NAME), RemoteFiles(worker))
    _, work = output_paths(batch, stuck.id, stuck.number)
    os.makedirs(work)
    passes.update(stuck.id, status="running")
    worker.away = True
    queue.recover()
    assert os.path.exists(work) and ledger.owed("mac")  # owed, not dropped

    worker.away = False
    queue.tick()
    assert not os.path.exists(work) and ledger.owed("mac") == []
