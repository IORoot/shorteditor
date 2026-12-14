from collector_server.production.picture_cache import PictureCache
import os

import pytest

from collector_server.production.catalog import StageLibrary
from collector_server.production.output_paths import output_paths
from collector_server.production.pieces import Piece, PiecesData, VideoData
from collector_server.production.registry import StageRegistry
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.runner import PassRunner
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService
from collector_server.production.stage_api import StageStep
from collector_server.shared.worker import LocalWorker
from tests.production.helpers import FakePipelines, FakeStage

NOW = "2026-11-26T10:00:00+00:00"
HIDDEN = ".stage-files"  # the card's hidden folder inside its output folder, for the files later stages read


class Scan(FakeStage):
    def __init__(self):
        super().__init__("scan", "Scan folder", {"none": "pieces"}, "first")
        self.hidden_at_start = None

    def run(self, data, settings, ctx):
        hidden = os.path.join(ctx.output_dir, HIDDEN)
        self.hidden_at_start = sorted(os.listdir(hidden)) if os.path.isdir(hidden) else []
        return PiecesData(items=[Piece(clip="a.mp4", clip_duration=2.0)])


class Join(FakeStage):
    def __init__(self):
        super().__init__("join", "Join in order", {"pieces": "video"})

    def run(self, data, settings, ctx):
        path = os.path.join(ctx.work_dir, "joined.mp4")
        with open(path, "wb") as video:
            video.write(b"joined")
        return VideoData(path=path, duration=2, size_bytes=6)


class Render(FakeStage):
    export = True  # approved at the end, so Clear output is offered

    def __init__(self):
        super().__init__("render", "Render", {"video": "video"}, "last")
        self.seen = []

    def run(self, data, settings, ctx):
        self.seen.append(data.path)
        path = os.path.join(ctx.output_dir, "final.mp4")
        with open(path, "wb") as video:
            video.write(b"final")
        return VideoData(path=path, duration=2, size_bytes=5)


@pytest.fixture
def env(db, tmp_path):
    ensure_schema(db)
    scan, join, render = Scan(), Join(), Render()
    registry = StageRegistry()
    for stage in (scan, join, render):
        registry.register(stage)
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    runner = PassRunner(batches, passes, logs, registry, FakePipelines(), lambda: NOW)
    service = ProductionService(batches, passes, logs, StageLibrary(registry), FakePipelines(), lambda: NOW, str(tmp_path / "out"), ["local"], pictures=PictureCache(str(tmp_path / "cache")))
    inbox = tmp_path / "in"
    inbox.mkdir()
    batch = batches.create("B", str(inbox), None, [StageStep(key="scan"), StageStep(key="join"), StageStep(key="render")], "any", str(tmp_path / "out"), NOW)
    card = passes.create(batch.id, NOW)

    class Env:
        pass

    e = Env()
    e.scan, e.join, e.render, e.passes, e.service, e.card = scan, join, render, passes, service, card
    e.batch = batch
    e.run = lambda: (runner.run(card.id, LocalWorker()), passes.get(card.id))[1]

    def folders():
        current = passes.get(card.id)
        return output_paths(batches.get(batch.id), current.id, current.number)

    e.folders = folders
    e.hidden = lambda: os.path.join(folders()[0], HIDDEN)
    return e


def row(done, key):
    return next(r for r in done.stages if r.key == key)


def test_each_stage_row_keeps_its_output_and_the_video_file(env):
    done = env.run()
    assert done.status == "approved"
    assert row(done, "scan").output == PiecesData(items=[Piece(clip="a.mp4", clip_duration=2.0)])
    join = row(done, "join").output
    assert isinstance(join, VideoData) and os.path.isfile(join.path)
    final = row(done, "render").output
    assert isinstance(final, VideoData) and os.path.isfile(final.path)


def test_a_file_a_later_stage_reads_is_in_the_hidden_folder_not_the_work_folder(env):
    done = env.run()
    _, work = env.folders()
    join = row(done, "join").output
    assert env.render.seen == [join.path]
    assert os.path.dirname(join.path) == env.hidden()
    assert not os.path.exists(work)


def test_a_new_full_run_clears_the_hidden_folder_before_it_starts(env):
    env.run()
    os.makedirs(env.hidden(), exist_ok=True)
    with open(os.path.join(env.hidden(), "stale.mp4"), "wb") as stale:
        stale.write(b"old")
    env.service.card_action(env.card.id, "rerun")
    env.run()
    assert env.scan.hidden_at_start == []
    assert not os.path.exists(os.path.join(env.hidden(), "stale.mp4"))


def test_clear_output_removes_the_hidden_folder(env):
    env.run()
    assert os.path.isdir(env.hidden())
    env.service.card_action(env.card.id, "clear_output")
    assert not os.path.exists(env.folders()[0])


def test_deleting_the_card_removes_the_hidden_folder(env):
    env.run()
    output = env.folders()[0]
    assert os.path.isdir(os.path.join(output, HIDDEN))
    env.service.card_action(env.card.id, "delete")
    assert not os.path.exists(output)


def test_choosing_after_a_block_runs_only_the_blocked_stage_again(env):
    from collector_server.production.stage_api import BlockedError

    counts = {"scan": 0, "join": 0, "render": 0}
    for name in counts:
        stage = getattr(env, name)
        original = stage.run

        def counted(data, settings, ctx, name=name, original=original):
            counts[name] += 1
            if name == "render" and counts[name] == 1:
                raise BlockedError("Check Postiz first", ["I checked Postiz: try again"])
            return original(data, settings, ctx)

        stage.run = counted
    blocked = env.run()
    assert blocked.status == "blocked"
    env.service.resolve_block(blocked.id, "I checked Postiz: try again")
    done = env.run()
    assert done.status == "approved"
    assert counts == {"scan": 1, "join": 1, "render": 2}
