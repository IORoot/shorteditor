import json

import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.errors import InvalidInputError
from collector_server.production.picture_cache import PictureCache
from collector_server.production.repositories import BatchRepository, LogRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService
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
        entry = self.tree.get(args[0])  # the folder listing
        if entry is None:
            on_line("error: No such file or directory")
            return 2
        for name in entry.get("folders", []):
            on_line(json.dumps({"name": name, "folder": True, "size": 0, "modified": 1.0}))
        for name in entry.get("files", []):
            on_line(json.dumps({"name": name, "folder": False, "size": 10, "modified": 1.0}))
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
