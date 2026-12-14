"""A worker source reads its clips from the worker's folder listing. The fake ssh runs the listing on this computer, so a
worker's folder here is a folder in tmp_path."""
from datetime import datetime

import pytest

from collector_server.collection.domain import CollectorRecord
from collector_server.collection.executor import TransferExecutor
from collector_server.collection.file_transfer import FileTransfer
from collector_server.collection.filter_preview import FilterPreviewer
from collector_server.collection.local_mover import LocalMover
from collector_server.collection.models import FilterGroup, FilterRule
from collector_server.collection.move_repository import MoveRepository
from collector_server.collection.planner import TransferPlanner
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


def test_moving_clips_on_a_worker_is_refused_until_transfers_run_there(db, collectors, planner, source, tmp_path):
    record: CollectorRecord = collectors.add_with_config(config_for(source, tmp_path / "out", source_type="worker", worker_id="ssh-1"))
    mover = LocalMover(planner, TransferExecutor(FileTransfer(), MoveRepository(db)))
    with pytest.raises(ValueError, match="worker"):
        mover.move(record, 1, lambda text: None)
    assert (source / "GX010412.MP4").exists()
