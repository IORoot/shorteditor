import pytest

from collector_server.production import batch_move
from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.models import NORMAL_MODE, PROCESS_ON_WORKER_MODE
from collector_server.production.move_files import MoveError
from collector_server.production.output_paths import folder_name
from collector_server.production.picture_cache import PictureCache
from collector_server.production.pieces import VideoData
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService
from collector_server.production.stage_api import StageStep
from collector_server.production.worker_store import FixedWorkers
from collector_server.shared.errors import StateError
from collector_server.shared.worker import LocalWorker, TransferError
from collector_server.shared.worker_files import LOCAL_FILES
from tests.production.helpers import FakePipelines

NOW = "2026-11-17T10:00:00+00:00"
STEPS = [StageStep(key="scan_folder"), StageStep(key="join_pieces")]


class DiskWorker(LocalWorker):
    """A worker whose disk is a folder on this computer. Each raw copy takes the next fault from `faults`: None copies
    the file whole, "stop" copies part of it and fails, "long" writes a copy of the wrong size."""

    def __init__(self, id, faults=()):
        super().__init__(id)
        self.faults = list(faults)
        self.copies = []

    def send_raw(self, local_path, remote_path, expected_size):
        self._copy(local_path, remote_path)

    def fetch_raw(self, remote_path, local_path, expected_size):
        self._copy(remote_path, local_path)

    def _copy(self, source, target):
        import os
        import shutil

        self.copies.append(target)
        fault = self.faults.pop(0) if self.faults else None
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if fault == "stop":
            with open(source, "rb") as file:
                head = file.read()[:1]
            with open(target, "wb") as file:
                file.write(head)
            raise TransferError("the copy did not arrive whole")
        shutil.copyfile(source, target)
        if fault == "long":
            with open(target, "ab") as file:
                file.write(b"!")


@pytest.fixture
def world(db, tmp_path):
    ensure_schema(db)
    mac, pc = DiskWorker("mac"), DiskWorker("pc")
    service = ProductionService(BatchRepository(db), PassRepository(db), LogRepository(db), StageLibrary(build_registry()), FakePipelines(), lambda: NOW,
                                str(tmp_path / "out"), pictures=PictureCache(str(tmp_path / "cache")), workers=FixedWorkers({"mac": mac, "pc": pc}),
                                final_root=str(tmp_path / "nas" / "final"))
    return service, mac, pc, tmp_path


def make_normal_batch(service, tmp_path):
    """A normal batch on worker mac: one card with a clip, and a finished video in review."""
    clips = tmp_path / "mac" / "clips"
    (clips / "class-1").mkdir(parents=True)
    (clips / "class-1" / "a.mp4").write_bytes(b"A" * 40)
    output = tmp_path / "mac" / "out"
    batch = service.create_batch("Coach", str(clips), None, "mac", str(output), steps=STEPS, auto_run=False)
    card = service._passes.for_batch(batch.id)[0]
    final = output / folder_name(batch) / f"pass-{card.number}" / "final.mp4"
    final.parent.mkdir(parents=True)
    final.write_bytes(b"F" * 25)
    service._passes.update(card.id, status="review", output=VideoData(path=str(final), duration=1.0, size_bytes=25))
    return batch, card, clips, final


def nas_output(tmp_path):
    return tmp_path / "nas" / "out"


def test_a_normal_batch_moves_to_a_worker_through_the_nas(world):
    service, _, _, tmp_path = world
    batch, card, clips, final = make_normal_batch(service, tmp_path)
    folder = folder_name(batch)

    moved = service.move_batch(batch.id, run_on="pc", output_root=str(nas_output(tmp_path)))

    assert moved.mode == PROCESS_ON_WORKER_MODE and moved.run_on == "pc"
    assert moved.output_root == str(nas_output(tmp_path))
    assert moved.input_folder == str(nas_output(tmp_path) / folder / "source")
    assert (nas_output(tmp_path) / folder / "source" / "class-1" / "a.mp4").read_bytes() == b"A" * 40
    moved_card = service._passes.get(card.id)
    assert moved_card.folder == str(nas_output(tmp_path) / folder / "source" / "class-1")
    assert moved_card.output.path == str(nas_output(tmp_path) / folder / f"pass-{card.number}" / "final.mp4")
    assert (nas_output(tmp_path) / folder / f"pass-{card.number}" / "final.mp4").read_bytes() == b"F" * 25
    assert not (clips / "class-1" / "a.mp4").exists()  # the worker's copies go only after the move committed
    assert not final.exists()


def test_a_worker_batch_moves_back_to_a_normal_batch_on_the_chosen_worker_folders(world):
    service, _, _, tmp_path = world
    batch, card, _, _ = make_normal_batch(service, tmp_path)
    folder = folder_name(batch)
    service.move_batch(batch.id, run_on="pc", output_root=str(nas_output(tmp_path)))
    back_in, back_out = tmp_path / "mac" / "back", tmp_path / "mac" / "back-out"
    back_in.mkdir(parents=True)

    moved = service.move_batch(batch.id, run_on="mac", input_folder=str(back_in), output_root=str(back_out))

    assert moved.mode == NORMAL_MODE and moved.run_on == "mac"
    assert moved.input_folder == str(back_in) and moved.output_root == str(back_out)
    assert (back_in / "class-1" / "a.mp4").read_bytes() == b"A" * 40
    assert (back_out / folder / f"pass-{card.number}" / "final.mp4").read_bytes() == b"F" * 25
    assert not (nas_output(tmp_path) / folder / "source" / "class-1" / "a.mp4").exists()
    assert not (nas_output(tmp_path) / folder / f"pass-{card.number}" / "final.mp4").exists()


def test_a_failed_copy_leaves_the_batch_unchanged_and_removes_the_destination_copies(world):
    service, mac, _, tmp_path = world
    batch, card, clips, final = make_normal_batch(service, tmp_path)
    before = service._batches.get(batch.id)
    before_card = service._passes.get(card.id)
    mac.faults = [None, "stop", "stop"]  # the clip copies; the finished video fails twice

    with pytest.raises(MoveError, match="final.mp4"):
        service.move_batch(batch.id, run_on="pc", output_root=str(nas_output(tmp_path)))

    assert service._batches.get(batch.id) == before
    assert service._passes.get(card.id) == before_card
    assert not (nas_output(tmp_path) / folder_name(batch) / "source" / "class-1" / "a.mp4").exists()
    assert not (nas_output(tmp_path) / folder_name(batch) / f"pass-{card.number}" / "final.mp4").exists()
    assert (clips / "class-1" / "a.mp4").read_bytes() == b"A" * 40
    assert final.read_bytes() == b"F" * 25


def test_a_failed_move_keeps_a_file_already_in_the_destination_that_the_move_never_wrote(world):
    service, mac, pc, tmp_path = world
    batch, card, clips, final = make_normal_batch(service, tmp_path)
    (clips / "class-1" / "b.mp4").write_bytes(b"B" * 30)  # a second clip, copied after the first
    service.move_batch(batch.id, run_on="pc", output_root=str(nas_output(tmp_path)))
    back_in, back_out = tmp_path / "mac" / "back", tmp_path / "mac" / "back-out"
    (back_in / "class-1").mkdir(parents=True)
    (back_in / "class-1" / "b.mp4").write_bytes(b"OLD")  # already in the worker folder; the move never copies it
    mac.faults = ["stop", "stop"]  # the first clip, a.mp4, fails twice, so b.mp4 is never copied

    with pytest.raises(MoveError, match="a.mp4"):
        service.move_batch(batch.id, run_on="mac", input_folder=str(back_in), output_root=str(back_out))

    assert (back_in / "class-1" / "b.mp4").read_bytes() == b"OLD"
    assert not (back_in / "class-1" / "a.mp4").exists()
    assert service._batches.get(batch.id).run_on == "pc"


def test_source_copies_are_still_present_when_the_database_rewrite_runs(world, monkeypatch):
    service, _, _, tmp_path = world
    batch, card, clips, final = make_normal_batch(service, tmp_path)
    real_rewrite = batch_move.rewrite_stored_paths
    seen = {}

    def checking_rewrite(db, moves, *args):
        seen["clip"] = (clips / "class-1" / "a.mp4").exists()
        seen["final"] = final.exists()
        real_rewrite(db, moves, *args)

    monkeypatch.setattr(batch_move, "rewrite_stored_paths", checking_rewrite)
    service.move_batch(batch.id, run_on="pc", output_root=str(nas_output(tmp_path)))

    assert seen == {"clip": True, "final": True}
    assert not (clips / "class-1" / "a.mp4").exists()
    assert not final.exists()


def test_a_failed_database_transaction_rolls_back_and_removes_the_destination_copies(world, monkeypatch):
    service, mac, _, tmp_path = world
    batch, card, clips, final = make_normal_batch(service, tmp_path)
    before = service._batches.get(batch.id)
    before_card = service._passes.get(card.id)
    real_rewrite = batch_move.rewrite_stored_paths

    def rewrite_then_fail(db, moves, *args):
        real_rewrite(db, moves, *args)  # changes rows inside the transaction, then the transaction fails
        raise RuntimeError("the database went away")

    monkeypatch.setattr(batch_move, "rewrite_stored_paths", rewrite_then_fail)
    with pytest.raises(RuntimeError, match="database went away"):
        service.move_batch(batch.id, run_on="pc", output_root=str(nas_output(tmp_path)))

    assert service._batches.get(batch.id) == before
    assert service._passes.get(card.id) == before_card
    assert not (nas_output(tmp_path) / folder_name(batch) / "source" / "class-1" / "a.mp4").exists()
    assert not (nas_output(tmp_path) / folder_name(batch) / f"pass-{card.number}" / "final.mp4").exists()
    assert (clips / "class-1" / "a.mp4").read_bytes() == b"A" * 40
    assert final.read_bytes() == b"F" * 25


def test_a_round_trip_leaves_the_cards_and_outputs_readable(world):
    service, _, _, tmp_path = world
    batch, card, _, _ = make_normal_batch(service, tmp_path)
    service.move_batch(batch.id, run_on="pc", output_root=str(nas_output(tmp_path)))
    back_in, back_out = tmp_path / "mac" / "back", tmp_path / "mac" / "back-out"
    back_in.mkdir(parents=True)

    service.move_batch(batch.id, run_on="mac", input_folder=str(back_in), output_root=str(back_out))

    after = service._batches.get(batch.id)
    cards = service._passes.for_batch(batch.id)
    assert after.id == batch.id and after.mode == NORMAL_MODE
    assert [c.id for c in cards] == [card.id]
    assert cards[0].status == "review"
    assert cards[0].folder == str(back_in / "class-1")
    with open(cards[0].output.path, "rb") as file:
        assert file.read() == b"F" * 25
    assert (back_in / "class-1" / "a.mp4").read_bytes() == b"A" * 40


@pytest.mark.parametrize("status", ["queued", "running"])
def test_a_move_is_refused_before_any_copy_while_a_card_is_queued_or_running(world, status):
    service, mac, pc, tmp_path = world
    batch, card, clips, final = make_normal_batch(service, tmp_path)
    service._passes.update(card.id, status=status)
    before = service._batches.get(batch.id)
    before_card = service._passes.get(card.id)

    with pytest.raises(StateError, match="This batch is waiting or running. Pause or stop it first"):
        service.move_batch(batch.id, run_on="pc", output_root=str(nas_output(tmp_path)))

    assert mac.copies == [] and pc.copies == []
    assert not nas_output(tmp_path).exists()
    assert service._batches.get(batch.id) == before
    assert service._passes.get(card.id) == before_card
    assert (clips / "class-1" / "a.mp4").read_bytes() == b"A" * 40
    assert final.read_bytes() == b"F" * 25


def test_a_paused_card_does_not_block_a_move(world):
    service, _, _, tmp_path = world
    batch, card, _, _ = make_normal_batch(service, tmp_path)
    service._passes.update(card.id, status="paused")

    moved = service.move_batch(batch.id, run_on="pc", output_root=str(nas_output(tmp_path)))

    assert moved.run_on == "pc"


def _bigger_clip(clips):
    # 41 bytes: the aggregate need is 73 (66 plus 10 percent, rounded up), not 74 from rounding each copy's headroom apart
    (clips / "class-1" / "a.mp4").write_bytes(b"A" * 41)


def test_a_move_is_refused_before_any_copy_when_the_destination_has_less_room_than_needed(world, monkeypatch):
    service, mac, pc, tmp_path = world
    batch, card, clips, final = make_normal_batch(service, tmp_path)
    _bigger_clip(clips)
    monkeypatch.setattr(LOCAL_FILES, "free", lambda path: 72)  # a normal batch moves to the NAS first
    before = service._batches.get(batch.id)
    before_card = service._passes.get(card.id)

    with pytest.raises(MoveError, match="needs 73 bytes free to take this move, but has 72"):
        service.move_batch(batch.id, run_on="pc", output_root=str(nas_output(tmp_path)))

    assert mac.copies == [] and pc.copies == []
    assert not nas_output(tmp_path).exists()
    assert service._batches.get(batch.id) == before
    assert service._passes.get(card.id) == before_card
    assert (clips / "class-1" / "a.mp4").read_bytes() == b"A" * 41
    assert final.read_bytes() == b"F" * 25


def test_a_move_goes_ahead_when_the_destination_has_exactly_the_room_needed(world, monkeypatch):
    service, _, _, tmp_path = world
    batch, card, clips, final = make_normal_batch(service, tmp_path)
    _bigger_clip(clips)
    monkeypatch.setattr(LOCAL_FILES, "free", lambda path: 73)

    moved = service.move_batch(batch.id, run_on="pc", output_root=str(nas_output(tmp_path)))

    assert moved.run_on == "pc"
