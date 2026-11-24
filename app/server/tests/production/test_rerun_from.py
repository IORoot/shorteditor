import os

import pytest

from collector_server.production.catalog import StageLibrary
from collector_server.production.pieces import VideoData
from collector_server.production.registry import StageRegistry
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.runner import PassRunner
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService, StateError
from collector_server.production.stage_api import StageError, StageStep
from collector_server.production.worker import LocalWorker
from tests.production.helpers import FakePipelines, FakeStage

NOW = "2026-11-22T10:00:00+00:00"


class Make(FakeStage):
    def __init__(self):
        super().__init__("make", "Make", {"none": "video"}, "first")
        self.runs = 0

    def run(self, data, settings, ctx):
        self.runs += 1
        path = os.path.join(ctx.output_dir, "output.mp4")
        with open(path, "wb") as video:
            video.write(b"video")
        return VideoData(path=path, duration=1, size_bytes=5)


class Post(FakeStage):
    export = True

    def __init__(self):
        super().__init__("post", "Post", {"video": "video"}, "last")
        self.seen, self.fail = [], True

    def run(self, data, settings, ctx):
        self.seen.append(data.path)
        if self.fail:
            raise StageError("Postiz said no")
        return data


@pytest.fixture
def env(db, tmp_path):
    ensure_schema(db)
    make, post = Make(), Post()
    registry = StageRegistry()
    registry.register(make)
    registry.register(post)
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    runner = PassRunner(batches, passes, logs, registry, FakePipelines(), lambda: NOW)
    service = ProductionService(batches, passes, logs, StageLibrary(registry), FakePipelines(), lambda: NOW, str(tmp_path / "out"), ["local"])
    inbox = tmp_path / "in"
    inbox.mkdir()
    batch = batches.create("B", str(inbox), None, [StageStep(key="make"), StageStep(key="post")], "any", str(tmp_path / "out"), NOW)
    card = passes.create(batch.id, NOW)

    class Env:
        pass

    e = Env()
    e.make, e.post, e.passes, e.logs, e.service, e.card, e.runner = make, post, passes, logs, service, card, runner
    e.run = lambda: (runner.run(card.id, LocalWorker()), passes.get(card.id))[1]
    return e


def test_a_failed_post_stage_runs_again_without_making_the_video_again(env):
    failed = env.run()
    assert failed.status == "failed" and env.make.runs == 1
    assert env.service.cards()[0].can_resume_from == [False, True]
    env.post.fail = False
    queued = env.service.rerun_from(env.card.id, 1)
    assert queued.status == "queued" and queued.resume_at == 1
    done = env.run()
    assert done.status == "approved" and done.error is None and done.resume_at is None
    assert env.make.runs == 1 and env.post.seen[0] == env.post.seen[1]
    assert [s.status for s in done.stages] == ["done", "done"]
    log = env.logs.for_pass(env.card.id, "pipeline")
    assert "Running again from Post" in log and log.count("Make started") == 1


def test_the_first_stage_and_a_card_without_its_video_cannot_run_alone(env):
    env.run()
    with pytest.raises(StateError, match="cannot run on its own"):
        env.service.rerun_from(env.card.id, 0)
    os.remove(env.passes.get(env.card.id).stages[0].video.path)
    assert env.service.cards()[0].can_resume_from == [False, False]
    with pytest.raises(StateError):
        env.service.rerun_from(env.card.id, 1)


def test_a_card_that_is_not_finished_cannot_run_from_a_stage(env):
    with pytest.raises(StateError, match="queued card"):
        env.service.rerun_from(env.card.id, 1)


def test_a_card_from_before_stages_kept_their_video_uses_its_result(env):
    env.post.fail = False
    done = env.run()
    stages = [row.model_dump(mode="json") for row in done.stages]
    for row in stages:
        row["video"] = None
    env.passes.update(env.card.id, stages=stages)
    assert env.service.cards()[0].can_resume_from == [False, True]
    env.service.rerun_from(env.card.id, 1)
    assert env.run().status == "approved" and env.make.runs == 1


def test_playing_again_replaces_the_record_of_a_post_that_was_queued(env):
    env.post.fail = False
    env.run()
    from collector_server.production.export_repository import ExportRepository

    exports = ExportRepository(env.passes.db, lambda: NOW)
    exports.update(exports.start(env.card.id, "abc", "caption"), status="queued", queue_id="q1")
    env.service.rerun_from(env.card.id, 1)
    assert exports.for_card(env.card.id) is None


def test_a_card_through_an_auto_export_stage_is_approved(env):
    env.post.fail = False
    assert env.run().status == "approved"


def test_a_manual_export_stage_holds_the_card_in_review_until_it_is_approved(env):
    env.post.fail = False
    env.post.holds_for_approval = staticmethod(lambda settings: True)
    held = env.run()
    assert held.status == "review" and held.output is not None and env.post.seen == []
    assert [s.key for s in held.stages] == ["make"]
    assert "Ready for approval: Post runs when you approve the card" in env.logs.for_pass(env.card.id, "pipeline")
    env.service.approve(env.card.id)
    assert env.passes.get(env.card.id).status == "queued"
    done = env.run()
    assert done.status == "approved" and len(env.post.seen) == 1 and env.make.runs == 1
    assert [s.key for s in done.stages] == ["make", "post"]


def test_a_pipeline_without_an_export_stage_still_ends_in_review(db, tmp_path):
    ensure_schema(db)
    make = Make()
    registry = StageRegistry()
    registry.register(make)
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    batch = batches.create("B", str(tmp_path), None, [StageStep(key="make")], "any", str(tmp_path / "out"), NOW)
    card = passes.create(batch.id, NOW)
    PassRunner(batches, passes, logs, registry, FakePipelines(), lambda: NOW).run(card.id, LocalWorker())
    assert passes.get(card.id).status == "review"
