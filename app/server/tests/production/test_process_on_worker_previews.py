import os

import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.models import StageRun
from collector_server.production.picture_cache import PictureCache
from collector_server.production.proxy_cache import ProxyCache
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService
from collector_server.production.worker_store import FixedWorkers
from collector_server.shared.ffmpeg import _binary
from tests.production.helpers import FFMPEG, FakePipelines, make_clip, requires_ffmpeg
from tests.production.test_ssh_worker import fake_ssh, make_worker  # noqa: F401  (fake_ssh is a fixture)

NOW = "2026-12-15T10:00:00+00:00"
CLIP = "IMG_0182.mp4"


class Env:
    """A process_on_worker batch whose clip is on the NAS folder, and a normal batch on the same worker for comparison.
    The worker is reached through the ssh stand-in, so every ssh call it receives is recorded."""

    def __init__(self, db, tmp_path, fake_ssh):
        ensure_schema(db)
        self.fake_ssh = fake_ssh
        self.worker = make_worker(ffmpeg_path=FFMPEG, ffprobe_path=_binary("ffprobe"))
        workers = FixedWorkers({"mac": self.worker})
        self.service = ProductionService(BatchRepository(db), PassRepository(db), LogRepository(db), StageLibrary(build_registry()), FakePipelines(),
                                         lambda: NOW, str(tmp_path / "out"), pictures=PictureCache(str(tmp_path / "cache")),
                                         workers=workers, proxies=ProxyCache(str(tmp_path / "proxies")))
        self.nas = tmp_path / "nas-in"
        self.nas.mkdir()
        make_clip(self.nas / CLIP, seconds=2)
        self.out = str(tmp_path / "out")

    def card(self, mode, folder_note):
        """A batch in `mode` with one card that scanned the clip. Returns (batch_id, card_id)."""
        batch = self.service._batches.create(f"Coach {folder_note}", str(self.nas), None, [], "mac", self.out, NOW, mode=mode)
        card = self.service._passes.create(batch.id, NOW, folder=str(self.nas))
        scan = StageRun(key="scan_folder", title="Scan folder", status="done", started_at=NOW, finished_at=NOW,
                        details={"kind": "clips", "total": 2.0, "clips": [{"name": CLIP, "start": 0, "end": 2.0, "length": 2.0}]})
        self.service._passes.update(card.id, stages=[scan.model_dump()])
        return batch.id, card.id


@pytest.fixture
def env(db, tmp_path, fake_ssh):  # noqa: F811
    return Env(db, tmp_path, fake_ssh)


@requires_ffmpeg
def test_a_process_on_worker_thumbnail_comes_from_the_nas_file_with_no_ssh_call(env):
    batch_id, _ = env.card("process_on_worker", "thumb")
    path = env.service.thumbnail_path(batch_id)
    assert path is not None and os.path.isfile(path)
    assert env.fake_ssh.calls() == []


@requires_ffmpeg
def test_a_process_on_worker_card_thumbnail_comes_from_the_nas_file_with_no_ssh_call(env):
    _, card_id = env.card("process_on_worker", "card-thumb")
    path = env.service.card_thumbnail_path(card_id)
    assert path is not None and os.path.isfile(path)
    assert env.fake_ssh.calls() == []


@requires_ffmpeg
def test_a_process_on_worker_frame_grab_comes_from_the_nas_file_with_no_ssh_call(env):
    _, card_id = env.card("process_on_worker", "still")
    path = env.service.still_path(card_id, CLIP, 0.5)
    assert path is not None and os.path.isfile(path)
    assert env.fake_ssh.calls() == []


def test_a_process_on_worker_timeline_is_opened_and_played_from_the_nas_file_with_no_ssh_call(env):
    _, card_id = env.card("process_on_worker", "timeline")
    assert env.service.open_timeline(card_id) == []  # the same as a batch on this computer: nothing to make
    assert env.service.strip_path(card_id, CLIP) is None
    assert env.service.clip_path(card_id, CLIP) == os.path.join(str(env.nas), CLIP)
    assert env.fake_ssh.calls() == []


def test_a_process_on_worker_trims_save_and_read_back_while_the_worker_is_unreachable(env, fake_ssh):
    from collector_server.production.models import TrimBody

    _, card_id = env.card("process_on_worker", "trims")
    fake_ssh.down("up.example")
    env.service.save_trims(card_id, CLIP, [TrimBody(start=0.5, end=1.5)])
    saved = env.service._passes.get(card_id).overrides["apply_trims"]["trims"][CLIP]
    assert saved == [{"start": 0.5, "end": 1.5}]
    assert fake_ssh.calls() == []


@requires_ffmpeg
def test_a_normal_batch_on_a_worker_still_makes_its_timeline_over_ssh(env):
    """The comparison: a batch whose clips are on the worker does reach it, so the stand-in really records calls."""
    _, card_id = env.card("normal", "normal")
    env.service.open_timeline(card_id)
    assert env.fake_ssh.calls() != []
