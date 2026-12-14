import pytest

from collector_server.production.output_paths import OutputFolderError, claim_root, remove_inside
from collector_server.production.runner import PassRunner, archived_cuts, current_cut_recipe
from collector_server.shared.worker import LocalWorker, WorkerUnreachable
from collector_server.shared.worker_files import LOCAL_FILES, RemoteFiles


class AwayWorker:
    id = "mac"

    def run(self, argv, on_line):
        raise WorkerUnreachable("no address answered (mac: Connection refused)")


@pytest.fixture(params=["local", "remote"])
def disk(request):
    """The same file operations on this computer's disk and through a worker (a local process stands in for the SSH one)."""
    return LOCAL_FILES if request.param == "local" else RemoteFiles(LocalWorker("mac"))


def test_files_are_made_read_moved_copied_and_removed_the_same_on_either_disk(disk, tmp_path):
    folder = str(tmp_path / "a" / "b")
    disk.makedirs(folder)
    assert disk.isdir(folder) and not disk.isfile(folder)
    disk.write_text(f"{folder}/note.json", '{"id": 3, "quote": "it\'s"}')
    assert disk.read_text(f"{folder}/note.json") == '{"id": 3, "quote": "it\'s"}'
    disk.copy(f"{folder}/note.json", f"{folder}/copy.json")
    disk.replace(f"{folder}/note.json", f"{folder}/moved.json")
    assert disk.listdir(folder) == ["copy.json", "moved.json"]
    assert disk.size(f"{folder}/moved.json") == len(disk.read_text(f"{folder}/moved.json").encode())
    disk.remove(f"{folder}/copy.json")
    disk.remove(f"{folder}/copy.json")  # already gone: not an error
    assert disk.listdir(folder) == ["moved.json"]
    disk.rmtree(str(tmp_path / "a"))
    assert not disk.exists(folder)


def test_paths_with_spaces_and_quotes_arrive_unchanged(disk, tmp_path):
    odd = str(tmp_path / "my clips" / "it's here")
    disk.makedirs(odd)
    disk.write_text(f"{odd}/a b.txt", "x")
    assert disk.listdir(odd) == ["a b.txt"]


def test_bytes_and_times_are_read_from_the_disk(disk, tmp_path):
    path = tmp_path / "frame.jpg"
    path.write_bytes(b"\xff\xd8\x00binary")
    assert disk.read_bytes(str(path)) == b"\xff\xd8\x00binary"
    assert disk.mtime(str(path)) == pytest.approx(path.stat().st_mtime)
    assert disk.created(str(path)) > 0


def test_a_missing_file_is_a_file_not_found_error_on_either_disk(disk, tmp_path):
    with pytest.raises(FileNotFoundError):
        disk.size(str(tmp_path / "nothing.mp4"))
    with pytest.raises(FileNotFoundError):
        disk.read_text(str(tmp_path / "nothing.json"))


def test_a_worker_that_is_away_raises_worker_unreachable_not_an_os_error(tmp_path):
    with pytest.raises(WorkerUnreachable):
        RemoteFiles(AwayWorker()).isdir(str(tmp_path))


def test_the_output_folder_is_claimed_and_cleaned_on_the_disk_the_batch_uses(disk, tmp_path):
    root = str(tmp_path / "out")
    claim_root(root, disk)
    disk.makedirs(f"{root}/batch/pass-1")
    remove_inside(root, f"{root}/batch/pass-1", disk)
    assert not disk.exists(f"{root}/batch/pass-1") and disk.isdir(root)


def test_a_folder_that_holds_other_files_is_refused_on_the_worker_too(disk, tmp_path):
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine" / "photo.jpg").write_text("x")
    with pytest.raises(OutputFolderError, match="already holds other files"):
        claim_root(str(tmp_path / "mine"), disk)


def test_a_folder_outside_the_claimed_output_folder_is_never_removed(disk, tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "keep.txt").write_text("x")
    remove_inside(str(tmp_path / "out"), str(tmp_path / "other"), disk)
    assert (tmp_path / "other" / "keep.txt").exists()


def test_a_stage_keeps_its_video_and_the_cuts_are_listed_through_the_workers_disk(tmp_path):
    from collector_server.production.pieces import VideoData
    from collector_server.production.runner import CUT_RECIPE, STAGE_FILES
    disk = RemoteFiles(LocalWorker("mac"))
    output, work = str(tmp_path / "out" / "pass-1"), str(tmp_path / "out" / ".work" / "1")
    disk.makedirs(work)
    (tmp_path / "out" / ".work" / "1" / "joined.mp4").write_bytes(b"video")
    kept = PassRunner._keep_video(VideoData(path=f"{work}/joined.mp4", duration=1, size_bytes=5), work, output, 0, disk)
    assert kept.path == f"{output}/{STAGE_FILES}/stage-01-joined.mp4" and disk.size(kept.path) == 5
    PassRunner._write_recipe(output, {"trims": {"a.mp4": [1, 2]}}, None, disk)
    assert current_cut_recipe(output, disk)["id"] == 1
    assert archived_cuts(output, disk) == [] and disk.isfile(f"{output}/{STAGE_FILES}/{CUT_RECIPE}")
