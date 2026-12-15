import os
import shutil

import pytest

from collector_server.production.move_files import TO_NAS, TO_WORKER, MoveError, list_files, move_files
from collector_server.shared.worker import LocalWorker, TransferError, WorkerUnreachable
from collector_server.shared.worker_files import LocalFiles


class DiskWorker(LocalWorker):
    """A worker whose disk is a folder on this computer. File operations run as they do on a real worker, and each raw copy
    takes the next fault from `faults`: "stop" copies part of the file and fails as a dropped stream does, "long" writes a
    copy of the wrong size without saying so, and None copies it whole."""

    def __init__(self, faults=()):
        super().__init__("disk")
        self.faults = list(faults)
        self.copies = []  # the destination of every raw copy, in order

    def send_raw(self, local_path, remote_path, expected_size):
        self._copy(local_path, remote_path)

    def fetch_raw(self, remote_path, local_path, expected_size):
        self._copy(remote_path, local_path)

    def _copy(self, source, target):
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


class UnreachableWorker(DiskWorker):
    def send_raw(self, local_path, remote_path, expected_size):
        raise WorkerUnreachable("no address answered")


@pytest.fixture
def batch(tmp_path):
    """A batch folder on the NAS with clips and a finished video in folders, plus a hidden file that must not move."""
    nas = tmp_path / "nas" / "batch"
    (nas / "class-1").mkdir(parents=True)
    (nas / "class-1" / "a.mp4").write_bytes(b"A" * 40)
    (nas / "class-1" / "b.mp4").write_bytes(b"B" * 60)
    (nas / "output").mkdir()
    (nas / "output" / "final.mp4").write_bytes(b"F" * 25)
    (nas / ".DS_Store").write_bytes(b"x")
    return nas


def worker_root(tmp_path):
    return str(tmp_path / "worker" / "batch")


def test_list_files_gives_every_visible_file_under_the_folder_as_a_relative_path_in_order(batch):
    assert list_files(LocalFiles(), str(batch)) == ["class-1/a.mp4", "class-1/b.mp4", "output/final.mp4"]


def test_clips_and_outputs_copy_to_the_worker_keeping_their_folders(batch, tmp_path):
    worker = DiskWorker()
    move_files(worker, TO_WORKER, str(batch), worker_root(tmp_path), list_files(LocalFiles(), str(batch)))
    copied = tmp_path / "worker" / "batch"
    assert (copied / "class-1" / "a.mp4").read_bytes() == b"A" * 40
    assert (copied / "class-1" / "b.mp4").read_bytes() == b"B" * 60
    assert (copied / "output" / "final.mp4").read_bytes() == b"F" * 25
    assert not (copied / ".DS_Store").exists()


def test_clips_and_outputs_copy_back_from_the_worker_keeping_their_folders(tmp_path):
    worker_side = tmp_path / "worker" / "batch"
    (worker_side / "class-1").mkdir(parents=True)
    (worker_side / "class-1" / "a.mp4").write_bytes(b"A" * 40)
    nas = tmp_path / "nas" / "batch"
    move_files(DiskWorker(), TO_NAS, str(nas), str(worker_side), ["class-1/a.mp4"])
    assert (nas / "class-1" / "a.mp4").read_bytes() == b"A" * 40


def test_a_dry_run_reports_the_count_and_total_bytes_and_copies_nothing(batch, tmp_path):
    worker = DiskWorker()
    plan = move_files(worker, TO_WORKER, str(batch), worker_root(tmp_path), list_files(LocalFiles(), str(batch)), dry_run=True)
    assert plan.count == 3
    assert plan.total_bytes == 40 + 60 + 25
    assert plan.space_needed == 125 + 13  # the total plus 10% headroom, rounded up
    assert worker.copies == []
    assert not (tmp_path / "worker").exists()


def test_a_copy_that_fails_its_size_check_is_copied_once_more(batch, tmp_path):
    worker = DiskWorker(faults=["long"])
    move_files(worker, TO_WORKER, str(batch), worker_root(tmp_path), ["class-1/a.mp4"])
    assert len(worker.copies) == 2
    assert (tmp_path / "worker" / "batch" / "class-1" / "a.mp4").read_bytes() == b"A" * 40


def test_a_copy_that_fails_twice_aborts_naming_the_file_and_removes_the_partial_copy(batch, tmp_path):
    worker = DiskWorker(faults=["long", "long"])
    with pytest.raises(MoveError, match="class-1/a.mp4"):
        move_files(worker, TO_WORKER, str(batch), worker_root(tmp_path), ["class-1/a.mp4"])
    assert not (tmp_path / "worker" / "batch" / "class-1" / "a.mp4").exists()


def test_a_transfer_that_stops_partway_is_copied_again_and_a_second_stop_leaves_no_partial_file(batch, tmp_path):
    worker = DiskWorker(faults=["stop", "stop"])
    with pytest.raises(MoveError, match="output/final.mp4"):
        move_files(worker, TO_WORKER, str(batch), worker_root(tmp_path), ["output/final.mp4"])
    assert not (tmp_path / "worker" / "batch" / "output" / "final.mp4").exists()


def test_a_transfer_that_stops_once_then_succeeds_is_copied_again_and_arrives_whole(batch, tmp_path):
    worker = DiskWorker(faults=["stop"])
    move_files(worker, TO_WORKER, str(batch), worker_root(tmp_path), ["output/final.mp4"])
    assert (tmp_path / "worker" / "batch" / "output" / "final.mp4").read_bytes() == b"F" * 25


def test_a_failed_copy_back_to_the_nas_leaves_no_partial_file(tmp_path):
    worker_side = tmp_path / "worker" / "batch"
    worker_side.mkdir(parents=True)
    (worker_side / "final.mp4").write_bytes(b"F" * 25)
    nas = tmp_path / "nas" / "batch"
    with pytest.raises(MoveError, match="final.mp4"):
        move_files(DiskWorker(faults=["long", "long"]), TO_NAS, str(nas), str(worker_side), ["final.mp4"])
    assert not (nas / "final.mp4").exists()


def test_a_destination_without_room_refuses_the_move_and_copies_nothing(batch, tmp_path):
    class FullDisk(LocalFiles):
        def free(self, path):
            return 10

    worker = DiskWorker()
    with pytest.raises(MoveError, match="138"):
        move_files(worker, TO_NAS, str(tmp_path / "nas" / "batch"), str(batch), list_files(LocalFiles(), str(batch)), nas=FullDisk())
    assert worker.copies == []


def test_a_worker_that_drops_during_the_move_is_reported_as_unreachable_not_as_a_bad_file(batch, tmp_path):
    with pytest.raises(WorkerUnreachable):
        move_files(UnreachableWorker(), TO_WORKER, str(batch), worker_root(tmp_path), ["class-1/a.mp4"])
