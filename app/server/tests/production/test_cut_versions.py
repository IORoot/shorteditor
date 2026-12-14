from collector_server.production.picture_cache import PictureCache
import os

import pytest

from collector_server.production.catalog import StageLibrary
from collector_server.production.pieces import Piece, PiecesData, VideoData
from collector_server.production.registry import StageRegistry
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.runner import PassRunner
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService, StateError
from collector_server.production.stage_api import StageStep
from collector_server.production.stages import detect_action as detect
from collector_server.shared.worker import LocalWorker
from tests.production.helpers import FakePipelines, FakeStage

NOW = "2026-11-24T10:00:00+00:00"


class Scan(FakeStage):
    def __init__(self, clip):
        super().__init__("scan", "Scan", {"none": "pieces"}, "first")
        self.clip = clip

    def run(self, data, settings, ctx):
        return PiecesData(items=[Piece(clip=self.clip, clip_duration=60)])


class Make(FakeStage):
    def __init__(self):
        super().__init__("make", "Make", {"pieces": "video"}, "last")

    def run(self, data, settings, ctx):
        path = os.path.join(ctx.output_dir, "output.mp4")
        with open(path, "wb") as video:
            video.write(b"video")
        self.seen = [(p.start, p.end) for p in data.items]
        return VideoData(path=path, duration=1, size_bytes=5)


@pytest.fixture
def env(db, tmp_path, monkeypatch):
    ensure_schema(db)
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"x")
    answers = iter(['{"actions": [{"start": 2, "end": 5}]}', '{"actions": [{"start": 10, "end": 12}]}', '{"actions": [{"start": 20, "end": 22}]}'])
    asked = []
    monkeypatch.setattr(detect, "first_content", lambda prompt, frames, length, files=None: [{"type": "text", "text": prompt}])
    monkeypatch.setattr(detect, "extract_frames", lambda ctx, piece, folder, fps: ["f.jpg"])
    monkeypatch.setattr(detect, "send", lambda model, messages, key: asked.append(1) or (next(answers), "stop"))
    make = Make()
    registry = StageRegistry()
    for stage in (Scan(str(clip)), detect.DetectAction(), make):
        registry.register(stage)
    batches, passes, logs = BatchRepository(db), PassRepository(db), LogRepository(db)
    runner = PassRunner(batches, passes, logs, registry, FakePipelines(), lambda: NOW, ai_key=lambda: "k")
    service = ProductionService(batches, passes, logs, StageLibrary(registry), FakePipelines(), lambda: NOW, str(tmp_path / "out"), ["local"], pictures=PictureCache(str(tmp_path / "cache")))
    inbox = tmp_path / "in"
    inbox.mkdir()
    steps = [StageStep(key="scan"), StageStep(key="detect_action", settings={"paddingBefore": 0, "paddingAfter": 0}), StageStep(key="make")]
    batch = batches.create("B", str(inbox), None, steps, "any", str(tmp_path / "out"), NOW)
    card = passes.create(batch.id, NOW)

    class Env:
        pass

    e = Env()
    e.service, e.passes, e.card, e.asked, e.make = service, passes, card, asked, make
    e.run = lambda: (runner.run(card.id, LocalWorker()), passes.get(card.id))[1]
    e.versions = lambda card: next(row.details["versions"][0] for row in card.stages if row.key == "detect_action")
    e.clip_key = lambda: detect.clip_key(Piece(clip=str(clip), clip_duration=60))
    return e


def test_the_card_reports_which_version_each_clip_uses(env):
    clip = env.versions(env.run())
    assert (clip["status"], clip["version"], [v["number"] for v in clip["versions"]]) == ("new", 1, [1])
    assert clip["versions"][0]["cuts"] == [[2.0, 5.0]]


def test_choosing_an_earlier_version_runs_the_card_again_without_asking_the_model(env):
    env.run()
    env.service.resend_cuts(env.card.id, None, confirm=True)
    env.run()
    assert len(env.asked) == 2
    env.service.select_cut_version(env.card.id, env.clip_key(), 1, confirm=True)
    card = env.run()
    assert len(env.asked) == 2 and env.make.seen == [(2.0, 5.0)]
    assert env.versions(card)["status"] == "stored" and env.versions(card)["version"] == 1


def test_sending_again_makes_a_new_version_once_and_later_runs_do_not_send(env):
    env.run()
    env.service.resend_cuts(env.card.id, env.clip_key(), confirm=True)
    card = env.run()
    assert (len(env.asked), env.versions(card)["version"], env.versions(card)["status"]) == (2, 2, "new")
    env.service.card_action(env.card.id, "rerun")
    card = env.run()
    assert len(env.asked) == 2 and env.versions(card)["status"] == "stored"


def test_a_finished_card_needs_confirmation_before_its_cuts_change(env):
    card = env.run()
    assert card.status == "approved" or card.status == "review"
    with pytest.raises(StateError, match="confirm"):
        env.service.resend_cuts(env.card.id, None, confirm=False)
    with pytest.raises(StateError, match="confirm"):
        env.service.select_cut_version(env.card.id, env.clip_key(), 1, confirm=False)
    assert env.passes.get(env.card.id).status == card.status


def test_an_unknown_version_is_refused(env):
    env.run()
    with pytest.raises(StateError, match="version"):
        env.service.select_cut_version(env.card.id, env.clip_key(), 9, confirm=True)


def test_choosing_a_version_does_not_ask_the_model_even_when_the_stage_always_sends(env):
    env.passes.db.execute("UPDATE production_batches SET steps = ?", ('[{"key": "scan", "enabled": true, "settings": {}}, {"key": "detect_action", "enabled": true, "settings": {"paddingBefore": 0, "paddingAfter": 0, "cutPoints": "always_send"}}, {"key": "make", "enabled": true, "settings": {}}]',))
    env.run()
    env.service.resend_cuts(env.card.id, None, confirm=True)
    env.run()
    assert len(env.asked) == 2
    env.service.select_cut_version(env.card.id, env.clip_key(), 1, confirm=True)
    card = env.run()
    assert len(env.asked) == 2 and env.versions(card)["version"] == 1


def test_a_second_card_sees_the_same_versions_and_keeps_its_own_choice(env):
    env.run()
    env.service.resend_cuts(env.card.id, None, confirm=True)
    env.run()  # card 1 now uses v2; v1 and v2 exist
    other = env.passes.create(env.card.batch_id, NOW)
    from collector_server.production.stages import cut_versions
    root = cut_versions.store_root(env.service._need_batch(env.card.batch_id).output_root)
    cut_versions.select(root, env.clip_key(), other.id, 1)
    assert cut_versions.selected(root, env.clip_key(), env.card.id) == 2
    assert cut_versions.selected(root, env.clip_key(), other.id) == 1
