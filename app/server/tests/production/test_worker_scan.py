import json

import pytest

from collector_server.production.stage_api import StageError
from collector_server.production.stages.scan_folder import STAGE as SCAN
from collector_server.shared.worker import WorkerUnreachable
from tests.production.helpers import make_ctx


class MacWorker:
    """Stands in for a worker whose disk holds the clips: it answers the folder listing and the probes, and can go away."""

    id = "mac"

    def __init__(self, tree):
        self.tree, self.away, self.calls = tree, False, []  # tree: folder path -> {"folders": [...], "files": [...]}

    def run(self, argv, on_line):
        self.calls.append(argv)
        if self.away:
            raise WorkerUnreachable("no address answered (mac: Connection refused)")
        if argv[0] == "python3":  # the folder listing
            entry = self.tree.get(argv[3])
            if entry is None:
                on_line("error: No such file or directory")
                return 2
            for name in entry.get("folders", []):
                on_line(json.dumps({"name": name, "folder": True, "size": 0, "modified": 1.0, "created": 1.0}))
            for name in entry.get("files", []):
                on_line(json.dumps({"name": name, "folder": False, "size": 10, "modified": 1.0, "created": 1.0}))
            return 0
        on_line("1920,1080,30/1" if "stream=width,height,avg_frame_rate" in " ".join(argv) else "5.0")  # a probe
        return 0


@pytest.fixture
def mac():
    return MacWorker({"/Volumes/clips": {"folders": ["sub", ".hidden"], "files": ["a.mp4", "notes.txt"]},
                      "/Volumes/clips/sub": {"files": ["b.mov"]}})


def test_a_batch_on_a_worker_scans_the_folder_on_the_worker(mac, tmp_path):
    ctx = make_ctx(tmp_path, input_folder="/Volumes/clips", worker=mac)
    ctx.scan_worker = mac
    data = SCAN.run(None, SCAN.settings_model(), ctx)
    assert [piece.clip for piece in data.items] == ["/Volumes/clips/a.mp4", "/Volumes/clips/sub/b.mov"]
    assert all(piece.clip_duration == 5.0 and piece.fps == 30.0 for piece in data.items)


def test_a_worker_scan_leaves_subfolders_out_when_asked(mac, tmp_path):
    ctx = make_ctx(tmp_path, input_folder="/Volumes/clips", worker=mac)
    ctx.scan_worker = mac
    data = SCAN.run(None, SCAN.settings_model(include_subfolders=False), ctx)
    assert [piece.clip for piece in data.items] == ["/Volumes/clips/a.mp4"]


def test_a_folder_missing_on_the_worker_fails_the_scan_with_a_clear_message(mac, tmp_path):
    ctx = make_ctx(tmp_path, input_folder="/Volumes/gone", worker=mac)
    ctx.scan_worker = mac
    with pytest.raises(StageError, match="does not exist on the worker"):
        SCAN.run(None, SCAN.settings_model(), ctx)


def test_a_worker_that_is_away_during_the_scan_is_unreachable_not_a_failure(mac, tmp_path):
    mac.away = True
    ctx = make_ctx(tmp_path, input_folder="/Volumes/clips", worker=mac)
    ctx.scan_worker = mac
    with pytest.raises(WorkerUnreachable):
        SCAN.run(None, SCAN.settings_model(), ctx)
