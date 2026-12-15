import json

import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.errors import InvalidInputError
from collector_server.production.picture_cache import PictureCache
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService, StateError
from collector_server.production.stage_api import StageStep
from collector_server.production.worker_store import FixedWorkers
from collector_server.shared.worker import WorkerUnreachable
from collector_server.shared.worker_files import FILES_SCRIPT
from tests.production.helpers import FakePipelines

NOW = "2026-11-17T10:00:00+00:00"
STEPS = [StageStep(key="scan_folder"), StageStep(key="join_pieces")]


class MacDisk:
    """A worker whose disk holds the folders: none of them exist on the machine the tests run on. It answers the file
    operations and the folder listing from a tree of folder -> {folders, files}, and can go away."""

    id = "mac"

    def __init__(self, tree):
        self.tree, self.away, self.made = tree, False, []

    def run(self, argv, on_line):
        if self.away:
            raise WorkerUnreachable("no address answered (mac: Connection refused)")
        script, op, args = argv[2], argv[3], argv[4:]
        if script == FILES_SCRIPT:
            answers = {"realpath": args[0] if args else None, "isdir": args[0] in self.tree, "lexists": args[0] in self.tree,
                       "exists": False, "listdir": sorted(self.tree.get(args[0], {}).get("folders", []) + self.tree.get(args[0], {}).get("files", []))}
            if op == "makedirs":
                self.made.append(args[0])
                self.tree.setdefault(args[0], {})
            elif op == "touch":
                return 0
            on_line("result: " + json.dumps(answers.get(op, True)))
            return 0
        entry = self.tree.get(op)  # the folder listing: its one argument, the path, comes where a file operation has its name
        if entry is None:
            on_line("error: No such file or directory")
            return 2
        for name in entry.get("folders", []):
            on_line(json.dumps({"name": name, "folder": True, "size": 0, "modified": 1.0, "created": 1.0}))
        for name in entry.get("files", []):
            on_line(json.dumps({"name": name, "folder": False, "size": 10, "modified": 1.0, "created": 1.0}))
        return 0


@pytest.fixture
def made(db, tmp_path):
    ensure_schema(db)
    mac = MacDisk({"/Volumes/clips": {"folders": ["class-1", "class-2", ".hidden"]}, "/Volumes/clips/class-1": {"files": ["a.mp4"]},
                   "/Volumes/clips/class-2": {"files": ["notes.txt"]}, "/Volumes": {"folders": ["clips"]}})
    service = ProductionService(BatchRepository(db), PassRepository(db), LogRepository(db), StageLibrary(build_registry()), FakePipelines(), lambda: NOW, str(tmp_path / "out"),
                                pictures=PictureCache(str(tmp_path / "cache")), workers=FixedWorkers({"mac": mac}))
    return service, mac


def test_a_batch_on_a_worker_is_checked_on_the_worker_not_on_this_disk(made):
    service, mac = made
    batch = service.create_batch("Coach", "/Volumes/clips", None, "mac", "/Volumes/out", steps=STEPS)
    assert batch.run_on == "mac" and batch.input_folder == "/Volumes/clips"
    assert not (service._default_root and __import__("os").path.exists("/Volumes/clips"))  # nothing was looked for on this disk
    assert [card.folder for card in service._passes.for_batch(batch.id)] == ["/Volumes/clips/class-1"]  # the folder that holds videos, found on the worker


def test_a_folder_missing_on_the_worker_is_refused_saying_so(made):
    service, _ = made
    with pytest.raises(InvalidInputError, match="does not exist on the worker"):
        service.create_batch("Coach", "/Volumes/gone", None, "mac", "/Volumes/out", steps=STEPS)


def test_a_worker_that_is_away_when_a_batch_is_made_is_unreachable_not_a_bad_folder(made):
    service, mac = made
    mac.away = True
    with pytest.raises(WorkerUnreachable):
        service.create_batch("Coach", "/Volumes/clips", None, "mac", "/Volumes/out", steps=STEPS)


def test_the_output_folder_must_not_overlap_the_input_folder_on_the_worker(made):
    service, _ = made
    with pytest.raises(InvalidInputError, match="must not overlap"):
        service.create_batch("Coach", "/Volumes/clips", None, "mac", "/Volumes/clips/out", steps=STEPS)


PATTERN = r"class-\d"


def bulk(**changes):
    from collector_server.production.models import BulkCreate

    return BulkCreate(**{"parent_folder": "/Volumes/clips", "pattern": PATTERN, "pipeline_id": 1, "run_on": "mac", "output_root": "/Volumes/out", "auto_run": True, **changes})


def test_the_folder_preview_for_a_worker_lists_the_workers_folders(made):
    service, _ = made
    preview = service.preview_folders("/Volumes/clips", PATTERN, "/Volumes/out", run_on="mac")
    assert [(item.name, item.clip_count, item.status) for item in preview.matches] == [("class-1", 1, "will_create"), ("class-2", 0, "no_videos")]


def test_a_bulk_create_for_a_worker_reads_the_folders_on_the_worker(made):
    service, _ = made
    result = service.create_batches(bulk())
    batch = result.created[0]
    assert batch.run_on == "mac"
    assert [card.folder for card in service._passes.for_batch(batch.id)] == ["/Volumes/clips/class-1"]
    assert [item.name for item in result.skipped] == ["class-2"]


def test_a_bulk_create_for_a_worker_that_is_away_waits_for_it_rather_than_reading_this_disk(made):
    service, mac = made
    mac.away = True
    with pytest.raises(WorkerUnreachable):
        service.create_batches(bulk())


def test_a_bulk_folder_missing_on_the_worker_is_refused_saying_so(made):
    service, _ = made
    with pytest.raises(InvalidInputError, match="does not exist on the worker"):
        service.create_batches(bulk(parent_folder="/Volumes/gone"))


def test_running_a_worker_bulk_batch_again_picks_up_new_folders_on_the_worker(made):
    service, mac = made
    batch = service.create_batches(bulk()).created[0]
    mac.tree["/Volumes/clips"]["folders"].append("class-3")
    mac.tree["/Volumes/clips/class-3"] = {"files": ["b.mov"]}
    for card in service._passes.for_batch(batch.id):
        service._passes.update(card.id, status="approved")
    service.run_again(batch.id, None)
    latest = service._runs.latest(batch.id)
    assert sorted(card.folder for card in service._passes.for_run(latest.id)) == ["/Volumes/clips/class-1", "/Volumes/clips/class-3"]


def test_a_new_batch_must_name_a_worker_when_one_exists(made):
    service, _ = made
    with pytest.raises(InvalidInputError, match="Choose a worker"):
        service.create_batch("Coach", "/Volumes/clips", None, "any", "/Volumes/out", steps=STEPS)
    with pytest.raises(InvalidInputError, match="Choose a worker"):
        service.create_batches(bulk(run_on="any"))


def test_a_batch_made_before_the_rule_keeps_its_any_and_can_still_be_edited(made, tmp_path):
    service, _ = made
    inbox = tmp_path / "old-clips"  # an "any" batch is checked on this computer's disk, so its folder is a real one here
    inbox.mkdir()
    old = service.create_batch("Old", str(inbox), None, "any", str(tmp_path / "old-out"), steps=STEPS, allow_any=True)  # what a converted watch does
    assert old.run_on == "any"
    edited = service.update_batch(old.id, "Renamed", None, run_on="any")  # the edit form sends the value it shows
    assert (edited.name, edited.run_on) == ("Renamed", "any")
    with pytest.raises(StateError, match="stays on the worker"):
        service.update_batch(old.id, None, None, run_on="mac")


def test_without_any_worker_a_batch_may_still_run_on_the_nas_disk(db, tmp_path):
    ensure_schema(db)
    service = ProductionService(BatchRepository(db), PassRepository(db), LogRepository(db), StageLibrary(build_registry()), FakePipelines(), lambda: NOW, str(tmp_path / "out"),
                                pictures=PictureCache(str(tmp_path / "cache")), workers=FixedWorkers({}))
    inbox = tmp_path / "in"
    inbox.mkdir()
    assert service.create_batch("Coach", str(inbox), None, "any", None, steps=STEPS).run_on == "any"


# "Process on worker": the folders stay on the NAS (this computer's disk), and the worker chosen in Settings renders.

PROCESS = "process_on_worker"


def nas_clips(tmp_path):
    clips = tmp_path / "nas-in"
    (clips / "class-1").mkdir(parents=True)
    (clips / "class-1" / "a.mp4").write_bytes(b"x")
    return clips


def test_a_batch_processed_on_a_worker_is_saved_with_its_mode_and_worker(made, tmp_path):
    service, _ = made
    clips = nas_clips(tmp_path)
    batch = service.create_batch("Coach", str(clips), None, "mac", str(tmp_path / "nas-out"), steps=STEPS, mode=PROCESS)
    stored = service._batches.get(batch.id)
    assert (stored.mode, stored.run_on, stored.input_folder) == (PROCESS, "mac", str(clips))
    assert [card.folder for card in service._passes.for_batch(batch.id)] == [str(clips / "class-1")]  # found on the NAS, not the worker


def test_a_batch_made_without_a_mode_is_a_normal_batch(made, tmp_path):
    service, _ = made
    clips = nas_clips(tmp_path)
    batch = service.create_batch("Coach", str(clips), None, "any", str(tmp_path / "nas-out"), steps=STEPS, allow_any=True)
    assert batch.mode == "normal"


def test_processing_on_a_worker_must_name_a_worker(made, tmp_path):
    service, _ = made
    clips = nas_clips(tmp_path)
    for run_on in ("any", "local"):
        with pytest.raises(InvalidInputError, match="Choose a worker to process this batch on"):
            service.create_batch("Coach", str(clips), None, run_on, str(tmp_path / "nas-out"), steps=STEPS, mode=PROCESS)


def test_processing_on_a_worker_needs_its_input_folder_on_the_nas(made, tmp_path):
    service, _ = made
    with pytest.raises(InvalidInputError, match="does not exist"):
        service.create_batch("Coach", "/Volumes/clips", None, "mac", str(tmp_path / "nas-out"), steps=STEPS, mode=PROCESS)  # only on the worker


def test_processing_on_a_worker_checks_the_output_folder_against_the_input_on_the_nas(made, tmp_path):
    service, _ = made
    clips = nas_clips(tmp_path)
    with pytest.raises(InvalidInputError, match="must not overlap"):
        service.create_batch("Coach", str(clips), None, "mac", str(clips / "out"), steps=STEPS, mode=PROCESS)


def test_a_bulk_create_processed_on_a_worker_keeps_its_mode_and_reads_the_nas(made, tmp_path):
    from collector_server.production.models import BulkCreate

    service, _ = made
    clips = nas_clips(tmp_path)
    request = BulkCreate(parent_folder=str(clips), pattern=r"class-\d", pipeline_id=1, run_on="mac", output_root=str(tmp_path / "nas-out"), auto_run=True, mode=PROCESS)
    batch = service.create_batches(request).created[0]
    assert (batch.mode, batch.run_on) == (PROCESS, "mac")
    assert [card.folder for card in service._passes.for_batch(batch.id)] == [str(clips / "class-1")]


def test_a_bulk_create_processed_on_a_worker_must_name_a_worker(made, tmp_path):
    from collector_server.production.models import BulkCreate

    service, _ = made
    clips = nas_clips(tmp_path)
    request = BulkCreate(parent_folder=str(clips), pattern=r"class-\d", pipeline_id=1, run_on="any", mode=PROCESS)
    with pytest.raises(InvalidInputError, match="Choose a worker to process this batch on"):
        service.create_batches(request)


def test_the_mode_of_a_batch_made_before_it_existed_is_normal(db, tmp_path):
    ensure_schema(db)
    db.execute("ALTER TABLE production_batches DROP COLUMN mode")  # what an old file looks like
    ensure_schema(db)
    db.execute("INSERT INTO production_batches (name, input_folder, steps, run_on, output_root, created_at) VALUES ('Old', '/in', '[]', 'any', '/out', ?)", (NOW,))
    [row] = BatchRepository(db).list()
    assert row.mode == "normal"
