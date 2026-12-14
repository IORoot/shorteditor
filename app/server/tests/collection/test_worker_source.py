"""A worker source reads its clips from the worker's folder listing. The fake ssh runs the listing on this computer, so a
worker's folder here is a folder in tmp_path."""
import os
from datetime import datetime

import pytest

from collector_server.collection.executor import TransferExecutor
from collector_server.collection.file_transfer import FileTransfer, TransferError
from collector_server.collection.filter_preview import FilterPreviewer
from collector_server.collection.local_mover import LocalMover
from collector_server.collection.models import FilterGroup, FilterRule
from collector_server.collection.move_repository import MoveRepository
from collector_server.collection.planner import TransferPlanner
from collector_server.collection.undo import UndoService
from collector_server.collection.worker_transfer import WorkerTransfer
from collector_server.shared.worker import WorkerUnreachable
from tests.conftest import LONDON
from tests.helpers import config_for, make_clip
from tests.production.test_ssh_worker import fake_ssh, make_worker  # noqa: F401  (fake_ssh is a fixture)

FILES = {  # name -> (day, hour, minute), November 2026
    "GX010412.MP4": (14, 9, 12), "GX010413.MP4": (14, 9, 48), "my raw clip.mov": (14, 10, 20),
    "edit v2.mp4": (7, 9, 30), "notes.md": (9, 8, 30), "sub/DJI_0087.MP4": (13, 19, 40),
    ".hidden.mp4": (13, 8, 0), ".cache/x.mp4": (13, 8, 0),
}
RULES = [
    [FilterRule(kind="name", value="GX")],
    [FilterRule(kind="name", value="raw")],
    [FilterRule(kind="weekday", days=[6])],
]


@pytest.fixture
def source(tmp_path):
    folder = tmp_path / "in"
    for name, (day, hour, minute) in FILES.items():
        make_clip(folder / name, datetime(2026, 11, day, hour, minute, tzinfo=LONDON), content=name.encode())
    return folder


@pytest.fixture
def planner(clock, fake_ssh):  # noqa: F811
    return TransferPlanner(clock, lambda worker_id: make_worker())


def previews(planner, clock, source, tmp_path, **overrides):
    config = config_for(source, tmp_path / "out", filters=[FilterGroup(rules=list(rules)) for rules in RULES], **overrides)
    return FilterPreviewer(planner, clock).preview(config)


def test_a_worker_source_gives_the_same_verdicts_as_a_local_source_with_the_same_files(planner, clock, source, tmp_path):
    local = previews(planner, clock, source, tmp_path)
    remote = previews(planner, clock, source, tmp_path, source_type="worker", worker_id="ssh-1")
    assert remote == local
    assert any(clip.selected for clip in remote.clips) and any(not clip.selected for clip in remote.clips)


def test_the_filter_preview_lists_the_worker_files_without_hidden_ones(planner, clock, source, tmp_path):
    result = previews(planner, clock, source, tmp_path, source_type="worker", worker_id="ssh-1")
    assert sorted(clip.name for clip in result.clips) == sorted(name for name in FILES if not name.startswith(".") and "/." not in name)


def test_a_worker_scan_plans_the_same_folders_and_files_as_a_local_scan(collectors, planner, source, tmp_path):
    def plan(**overrides):
        record = collectors.add_with_config(config_for(source, tmp_path / "out", **overrides))
        return planner.plan(record)

    local, remote = plan(), plan(source_type="worker", worker_id="ssh-1")
    assert [(g.folder, [(f.source, f.name, f.size) for f in g.files]) for g in remote.groups] == [(g.folder, [(f.source, f.name, f.size) for f in g.files]) for g in local.groups]
    assert remote.notes == local.notes


def test_dates_from_the_filename_are_the_same_on_a_worker(planner, clock, tmp_path):
    folder = tmp_path / "in"
    make_clip(folder / "GX_20261101_101500.mp4", datetime(2026, 11, 20, 9, 0, tzinfo=LONDON))
    options = dict(date_source="filename", filename_pattern="GX_YYYYMMDD_HHmmss")
    local = previews(planner, clock, folder, tmp_path, **options)
    assert previews(planner, clock, folder, tmp_path, source_type="worker", worker_id="ssh-1", **options).clips[0].when == local.clips[0].when


def test_the_output_folder_inside_a_worker_source_is_skipped(collectors, planner, source, tmp_path):
    make_clip(source / "collected" / "already.mp4", datetime(2026, 11, 14, 9, 0, tzinfo=LONDON))
    record = collectors.add_with_config(config_for(source, source / "collected", source_type="worker", worker_id="ssh-1"))
    assert "already.mp4" not in [f.name for g in planner.plan(record).groups for f in g.files]


def test_a_new_folder_avoids_one_that_already_exists_on_the_worker(collectors, planner, source, tmp_path):
    out = tmp_path / "out"
    config = config_for(source, out, source_type="worker", worker_id="ssh-1", filters=[FilterGroup(rules=[FilterRule(kind="name", value="edit v2")])])
    first = planner.plan(collectors.add_with_config(config)).groups[0].folder
    (out / first).mkdir(parents=True)
    assert planner.plan(collectors.add_with_config(config)).groups[0].folder == f"{first}-2"


def test_a_worker_source_folder_that_is_not_there_is_not_found(collectors, planner, clock, tmp_path):
    record = collectors.add_with_config(config_for(tmp_path / "nope", tmp_path / "out", source_type="worker", worker_id="ssh-1"))
    with pytest.raises(FileNotFoundError, match="Input folder not found"):
        planner.plan(record)
    with pytest.raises(FileNotFoundError, match="not found"):
        FilterPreviewer(planner, clock).preview(record.config())


def test_a_worker_source_without_any_worker_to_read_it_says_so(clock, collectors, source, tmp_path):
    record = collectors.add_with_config(config_for(source, tmp_path / "out", source_type="worker", worker_id="ssh-1"))
    with pytest.raises(ValueError, match="Worker sources"):
        TransferPlanner(clock).plan(record)


class NoLocalDisk(FileTransfer):
    """Any transfer on this computer's disk fails the test: a worker collector must never use it."""

    def make_folders(self, destination):
        raise AssertionError("touched the local disk")

    move = copy = link = exists = remove = remove_folder = make_folders


def worker_mover(db, planner, fake_ssh):
    moves = MoveRepository(db)
    return LocalMover(planner, TransferExecutor(NoLocalDisk(), moves), lambda worker_id: TransferExecutor(WorkerTransfer(make_worker()), moves)), moves


def worker_record(collectors, source, tmp_path, **overrides):
    overrides.setdefault("filters", [FilterGroup(rules=[FilterRule(kind="name", value="GX")])])
    return collectors.add_with_config(config_for(source, tmp_path / "out", source_type="worker", worker_id="ssh-1", **overrides))


def started_run(runs, clock, record):
    """The runs row a move's file log points at: the log needs a real run to belong to."""
    return runs.add(record.id, clock.now(), "manual", "running", "Starting…")


def collected(tmp_path):
    return sorted(str(p.relative_to(tmp_path / "out")) for p in (tmp_path / "out").rglob("*") if p.is_file() or p.is_symlink())


def test_a_worker_move_runs_on_the_worker_and_puts_the_clips_in_the_output_folder(db, collectors, runs, clock, planner, fake_ssh, source, tmp_path):
    mover, moves = worker_mover(db, planner, fake_ssh)
    record = worker_record(collectors, source, tmp_path)
    run = started_run(runs, clock, record)
    result = mover.move(record, run.id, lambda text: None)
    assert result == "Moved 2 clips into 1 folder"
    assert collected(tmp_path) == ["2026-11-14_Sat_coach/GX010412.MP4", "2026-11-14_Sat_coach/GX010413.MP4"]
    assert not (source / "GX010412.MP4").exists()
    assert (tmp_path / "out/2026-11-14_Sat_coach/GX010412.MP4").read_bytes() == b"GX010412.MP4"
    assert moves.count(run.id) == 2
    assert fake_ssh.calls()  # the work went over the worker's connection


def test_a_worker_copy_keeps_the_originals(db, collectors, runs, clock, planner, fake_ssh, source, tmp_path):
    mover, _ = worker_mover(db, planner, fake_ssh)
    record = worker_record(collectors, source, tmp_path, transfer="copy")
    result = mover.move(record, started_run(runs, clock, record).id, lambda text: None)
    assert result == "Copied 2 clips into 1 folder"
    assert (source / "GX010412.MP4").read_bytes() == b"GX010412.MP4"
    assert len(collected(tmp_path)) == 2


def test_a_worker_link_makes_links_to_the_originals(db, collectors, runs, clock, planner, fake_ssh, source, tmp_path):
    mover, _ = worker_mover(db, planner, fake_ssh)
    record = worker_record(collectors, source, tmp_path, transfer="link")
    mover.move(record, started_run(runs, clock, record).id, lambda text: None)
    link = tmp_path / "out/2026-11-14_Sat_coach/GX010412.MP4"
    assert link.is_symlink() and os.readlink(link) == str(source / "GX010412.MP4")


def test_a_path_with_spaces_and_quotes_is_transferred_whole(db, collectors, runs, clock, planner, fake_ssh, tmp_path):
    folder = tmp_path / "my clips"
    make_clip(folder / "it's a raw.mov", datetime(2026, 11, 14, 9, 0, tzinfo=LONDON))
    mover, _ = worker_mover(db, planner, fake_ssh)
    record = worker_record(collectors, folder, tmp_path, filters=[FilterGroup(rules=[FilterRule(kind="name", value="raw")])])
    mover.move(record, started_run(runs, clock, record).id, lambda text: None)
    assert collected(tmp_path) == ["2026-11-14_Sat_coach/it's a raw.mov"]


def test_the_folders_a_worker_run_creates_are_logged_for_undo(db, collectors, runs, clock, planner, fake_ssh, source, tmp_path):
    mover, moves = worker_mover(db, planner, fake_ssh)
    record = worker_record(collectors, source, tmp_path)
    run = started_run(runs, clock, record)
    mover.move(record, run.id, lambda text: None)
    assert [m.transfer for m in moves.for_run(run.id)][0] == "mkdir"


def test_a_worker_move_stops_and_says_why_when_a_clip_cannot_be_transferred(db, collectors, runs, clock, planner, fake_ssh, source, tmp_path):
    mover, moves = worker_mover(db, planner, fake_ssh)
    record = worker_record(collectors, source, tmp_path)
    (tmp_path / "out" / "2026-11-14_Sat_coach").mkdir(parents=True)
    (tmp_path / "out" / "2026-11-14_Sat_coach" / "GX010413.MP4").write_bytes(b"in the way")
    plan = planner.plan(record)  # the planner avoids the existing folder, so build the clash by hand
    plan.groups[0].files[1] = plan.groups[0].files[1].__class__(plan.groups[0].files[1].source, str(tmp_path / "out" / "2026-11-14_Sat_coach" / "GX010413.MP4"), 1)
    with pytest.raises(TransferError, match="Stopped after 1 of 2: Destination already exists"):
        TransferExecutor(WorkerTransfer(make_worker()), moves).execute(plan, "copy", started_run(runs, clock, record).id, lambda text: None)


def test_an_unreachable_worker_fails_the_run_without_touching_any_clip(db, collectors, planner, fake_ssh, source, tmp_path):
    record = worker_record(collectors, source, tmp_path)
    mover, _ = worker_mover(db, planner, fake_ssh)
    fake_ssh.down("up.example")
    with pytest.raises(WorkerUnreachable):
        mover.move(record, 1, lambda text: None)
    assert (source / "GX010412.MP4").exists()


def test_a_worker_collector_without_a_worker_to_move_on_says_so(db, collectors, planner, source, tmp_path):
    mover = LocalMover(planner, TransferExecutor(NoLocalDisk(), MoveRepository(db)))
    with pytest.raises(ValueError, match="Worker sources"):
        mover.move(worker_record(collectors, source, tmp_path), 1, lambda text: None)


@pytest.fixture
def worker_undo(db, collectors, runs, clock, planner, fake_ssh, source, tmp_path):
    """A finished worker move, and an UndoService that has the local disk forbidden to it."""
    mover, moves = worker_mover(db, planner, fake_ssh)
    record = worker_record(collectors, source, tmp_path)
    run = runs.add(record.id, clock.now(), "manual", "running", "Starting…")
    mover.move(record, run.id, lambda text: None)
    runs.update(run.id, status="done", can_undo=True)
    return run, UndoService(moves, runs, NoLocalDisk(), collectors, lambda worker_id: WorkerTransfer(make_worker()))


def test_undoing_a_worker_run_puts_the_clips_back_on_the_worker(worker_undo, fake_ssh, source, tmp_path):
    run, undo = worker_undo
    result = undo.undo(run.id)
    assert (source / "GX010412.MP4").read_bytes() == b"GX010412.MP4"
    assert (source / "GX010413.MP4").exists()
    assert not (tmp_path / "out" / "2026-11-14_Sat_coach").exists()  # the folder the run made is removed once empty
    assert result.can_undo is False and result.outcome.endswith("Undone: restored 2")


def test_undoing_a_worker_run_skips_a_clip_whose_old_place_is_taken(worker_undo, source):
    run, undo = worker_undo
    (source / "GX010412.MP4").write_bytes(b"a new clip")
    result = undo.undo(run.id)
    assert result.outcome.endswith("Undone: restored 1, 1 could not be restored")
    assert (source / "GX010412.MP4").read_bytes() == b"a new clip"


def test_undoing_a_worker_copy_removes_the_copies_on_the_worker(db, collectors, runs, clock, planner, fake_ssh, source, tmp_path):
    mover, moves = worker_mover(db, planner, fake_ssh)
    record = worker_record(collectors, source, tmp_path, transfer="copy")
    run = runs.add(record.id, clock.now(), "manual", "running", "Starting…")
    mover.move(record, run.id, lambda text: None)
    runs.update(run.id, status="done", can_undo=True)
    UndoService(moves, runs, NoLocalDisk(), collectors, lambda worker_id: WorkerTransfer(make_worker())).undo(run.id)
    assert collected(tmp_path) == [] and (source / "GX010412.MP4").exists()


def test_a_worker_created_time_is_the_files_creation_time_not_its_modified_time(planner, clock, source, tmp_path):
    options = dict(date_source="created")
    local = previews(planner, clock, source, tmp_path, **options)
    remote = previews(planner, clock, source, tmp_path, source_type="worker", worker_id="ssh-1", **options)
    assert remote == local
