from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from collector_server.shared.ffmpeg import FfmpegRunner, _binary
from collector_server.shared.worker import LocalWorker
from collector_server.tagging.file_repository import FileRepository
from collector_server.tagging.thumbnails import ThumbnailCache

from .support import FakeSend, brightness_of, make_client, make_ramp_video, register, requires_ffmpeg, write_png

API = "/api/tagging"
JPEG = b"\xff\xd8\xff\xe0" + b"fake-jpeg-bytes" * 20 + b"\xff\xd9"  # a start, a body and the end marker: a whole JPEG as far as the cache can tell


class FakeFfmpeg(FfmpegRunner):
    """Makes a picture or proxy without running FFmpeg: writes fixed bytes to the target. Used for tagging, not for thumbnails."""

    def __init__(self) -> None:
        super().__init__(LocalWorker(), lambda line: None)

    def run(self, args: list[str]) -> None:
        Path(args[-1]).write_bytes(b"pretend-bytes" * 10)

    def has_video(self, path: str) -> bool:
        return True

    def duration(self, path: str) -> float:
        return 4.0


class FakeGrab:
    """Stands in for the shared frame grab. Records each call (source, at, target, width). outcome says what it does:
    "write" a JPEG at the target, "fail" without a file, "partial" a half-written file then a timeout, "timeout" with nothing written,
    or "truncated" a file with the JPEG start but no end marker, reported as a clean run."""

    def __init__(self, outcome: str = "write", delay: float = 0.0) -> None:
        self.outcome, self.delay = outcome, delay
        self.calls: list[tuple[str, str, str, int]] = []
        self._lock = threading.Lock()

    def __call__(self, source, at, target, *, width, pixel_format=None, output_options=()) -> bool:
        with self._lock:
            self.calls.append((source, at, target, width))
        if self.delay:
            time.sleep(self.delay)
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        if self.outcome == "write":
            Path(target).write_bytes(JPEG)
            return True
        if self.outcome == "partial":
            Path(target).write_bytes(JPEG[:9])
            raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=120)
        if self.outcome == "timeout":
            raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=120)
        if self.outcome == "truncated":
            Path(target).write_bytes(JPEG[:-2])  # the start bytes are there, the end marker is not
            return True
        return False


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "media"
    path.mkdir()
    return path


@pytest.fixture
def thumbs_folder(tmp_path):
    return tmp_path / "thumbnails"


@pytest.fixture
def grab():
    return FakeGrab()


def make_app(db, thumbs_folder, grab, send=None, ffmpeg=None):
    return make_client(db, send, ffmpeg=ffmpeg, thumbnails=ThumbnailCache(str(thumbs_folder), grab=grab))


def registered(db, folder, name, *, kind="image", content=b"original-bytes"):
    (folder / name).write_bytes(content)
    return register(db, folder, name, kind=kind)


def url(file_id):
    return f"{API}/files/{file_id}/thumbnail"


def jpgs(thumbs_folder):
    return sorted(p.name for p in thumbs_folder.glob("*.jpg")) if thumbs_folder.exists() else []


def leftovers(thumbs_folder):
    return sorted(p.name for p in thumbs_folder.iterdir()) if thumbs_folder.exists() else []


def picture_size(path) -> str:
    return subprocess.run(
        [_binary("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


def data_url(data: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


# ---- making, caching and reusing ---------------------------------------------------------------------------------------


@requires_ffmpeg
def test_the_first_request_makes_a_320_pixel_wide_jpeg_and_returns_it(db, folder, thumbs_folder, tmp_path):
    png = write_png(folder / "still.png", 640, 480)
    file_id = register(db, folder, "still.png", kind="image")
    client = make_client(db, thumbnails=ThumbnailCache(str(thumbs_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content[:3] == b"\xff\xd8\xff"
    saved = tmp_path / "returned.jpg"
    saved.write_bytes(response.content)
    assert picture_size(saved) == "320x240"  # height kept in proportion
    assert len(jpgs(thumbs_folder)) == 1


@requires_ffmpeg
def test_a_video_thumbnail_is_taken_from_one_second_in(db, folder, thumbs_folder, tmp_path):
    make_ramp_video(folder / "ramp.mp4", seconds=3)  # brightness rises across 3 seconds: about 85 at one second
    file_id = register(db, folder, "ramp.mp4", kind="video")
    client = make_client(db, thumbnails=ThumbnailCache(str(thumbs_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 200, response.text
    assert 60 <= brightness_of(data_url(response.content), tmp_path) <= 110


@requires_ffmpeg
def test_a_video_shorter_than_a_second_falls_back_to_its_first_frame(db, folder, thumbs_folder, tmp_path):
    subprocess.run(
        [_binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=white:s=64x48:r=10:d=0.5", str(folder / "short.mp4")], check=True
    )
    file_id = register(db, folder, "short.mp4", kind="video")
    client = make_client(db, thumbnails=ThumbnailCache(str(thumbs_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 200, response.text  # the one-second frame does not exist, so the first one is taken
    assert brightness_of(data_url(response.content), tmp_path) > 200


def test_a_second_request_is_served_from_the_cache_without_running_ffmpeg(db, folder, thumbs_folder, grab):
    file_id = registered(db, folder, "a.jpg")
    client = make_app(db, thumbs_folder, grab)

    first = client.get(url(file_id))
    second = client.get(url(file_id))

    assert first.status_code == second.status_code == 200
    assert first.content == second.content == JPEG
    assert len(grab.calls) == 1


def test_a_changed_size_gets_a_new_thumbnail_and_the_old_one_is_replaced(db, folder, thumbs_folder, grab):
    file_id = registered(db, folder, "a.jpg", content=b"short")
    client = make_app(db, thumbs_folder, grab)
    client.get(url(file_id))
    (folder / "a.jpg").write_bytes(b"a much longer original than before")

    response = client.get(url(file_id))

    assert response.status_code == 200
    assert len(grab.calls) == 2
    assert len(jpgs(thumbs_folder)) == 1  # the old thumbnail is gone, not kept beside the new


def test_a_changed_modification_time_alone_gets_a_new_thumbnail(db, folder, thumbs_folder, grab):
    file_id = registered(db, folder, "a.jpg")
    client = make_app(db, thumbs_folder, grab)
    client.get(url(file_id))
    stat = os.stat(folder / "a.jpg")
    os.utime(folder / "a.jpg", ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000_000))

    client.get(url(file_id))

    assert len(grab.calls) == 2
    assert len(jpgs(thumbs_folder)) == 1


def test_a_retag_keeps_the_cached_thumbnail(db, folder, thumbs_folder, grab):
    file_id = registered(db, folder, "a.jpg")
    answer = json.dumps({"tags": [{"name": "balance", "confidence": 0.9}], "proposals": []})
    client = make_app(db, thumbs_folder, grab, send=FakeSend(answer), ffmpeg=FakeFfmpeg())
    client.post(f"{API}/tags", json={"name": "balance"})
    before = client.get(url(file_id)).content
    kept = jpgs(thumbs_folder)

    tagged = client.post(f"{API}/files/{file_id}/tag")
    after = client.get(url(file_id))

    assert tagged.status_code == 200, tagged.text
    assert after.content == before
    assert len(grab.calls) == 1
    assert jpgs(thumbs_folder) == kept


def test_the_cache_is_keyed_by_file_identity_so_another_file_gets_its_own(db, folder, thumbs_folder, grab):
    first = registered(db, folder, "a.jpg")
    second = registered(db, folder, "b.jpg", content=b"other")
    client = make_app(db, thumbs_folder, grab)

    client.get(url(first))
    client.get(url(second))

    assert len(grab.calls) == 2
    assert len(jpgs(thumbs_folder)) == 2


# ---- not available -----------------------------------------------------------------------------------------------------


@requires_ffmpeg
def test_an_unreadable_file_gives_404_and_leaves_nothing_in_the_folder(db, folder, thumbs_folder):
    (folder / "broken.mp4").write_bytes(b"not a video")
    file_id = register(db, folder, "broken.mp4", kind="video")
    client = make_client(db, thumbnails=ThumbnailCache(str(thumbs_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 404
    assert response.json()["detail"]  # a plain message the placeholder can show
    assert leftovers(thumbs_folder) == []


@pytest.mark.parametrize("outcome", ["fail", "timeout", "partial"])
def test_a_grab_that_fails_gives_404_with_no_partial_file_left(db, folder, thumbs_folder, outcome):
    file_id = registered(db, folder, "a.jpg")
    client = make_app(db, thumbs_folder, FakeGrab(outcome))

    response = client.get(url(file_id))

    assert response.status_code == 404
    assert leftovers(thumbs_folder) == []


def test_a_half_written_file_is_never_served(db, folder, thumbs_folder):
    file_id = registered(db, folder, "a.jpg")
    failing = FakeGrab("partial")
    client = make_app(db, thumbs_folder, failing)
    assert client.get(url(file_id)).status_code == 404
    stale_temporary = failing.calls[-1][2]  # the temporary name the thumbnail was being written under
    Path(stale_temporary).write_bytes(b"half")  # left behind by a process that was stopped

    client = make_app(db, thumbs_folder, FakeGrab("write"))
    response = client.get(url(file_id))

    assert response.status_code == 200
    assert response.content == JPEG  # the new whole thumbnail, not the half one
    assert len(jpgs(thumbs_folder)) == 1
    assert leftovers(thumbs_folder) == jpgs(thumbs_folder)  # the stale temporary name is gone
    assert not Path(stale_temporary).exists()


@pytest.mark.parametrize("how", ["flagged", "deleted"])
def test_a_missing_file_gives_404_without_running_ffmpeg(db, folder, thumbs_folder, grab, how):
    file_id = registered(db, folder, "a.jpg")
    client = make_app(db, thumbs_folder, grab)
    if how == "flagged":
        FileRepository(db).mark_missing([file_id])
    else:
        os.remove(folder / "a.jpg")

    response = client.get(url(file_id))

    assert response.status_code == 404
    assert grab.calls == []


def test_a_cached_thumbnail_of_a_file_that_goes_missing_stays_until_it_is_cleared(db, folder, thumbs_folder, grab):
    file_id = registered(db, folder, "a.jpg")
    client = make_app(db, thumbs_folder, grab)
    client.get(url(file_id))
    FileRepository(db).mark_missing([file_id])

    assert client.get(url(file_id)).status_code == 404
    assert len(jpgs(thumbs_folder)) == 1  # still cached: it goes when the file is cleared


# ---- the request itself ------------------------------------------------------------------------------------------------


def test_the_endpoint_takes_no_path_from_the_client(db, folder, thumbs_folder, grab):
    file_id = registered(db, folder, "a.jpg")
    client = make_app(db, thumbs_folder, grab)

    response = client.get(url(file_id), params={"path": "/etc/hosts"})

    assert response.status_code == 200
    assert grab.calls[0][0] == f"file:{folder / "a.jpg"}"  # the path from the database, not the query


def test_the_original_file_keeps_its_bytes_and_modification_time(db, folder, thumbs_folder, tmp_path):
    write_png(folder / "still.png", 640, 480)
    file_id = register(db, folder, "still.png", kind="image")
    before = (hashlib.sha256((folder / "still.png").read_bytes()).hexdigest(), os.stat(folder / "still.png").st_mtime_ns)
    client = make_client(db, thumbnails=ThumbnailCache(str(thumbs_folder)))

    client.get(url(file_id))

    after = (hashlib.sha256((folder / "still.png").read_bytes()).hexdigest(), os.stat(folder / "still.png").st_mtime_ns)
    assert after == before
    assert sorted(p.name for p in folder.iterdir()) == ["still.png"]  # nothing written beside the original


def test_the_response_can_be_kept_but_is_checked_again_against_the_file(db, folder, thumbs_folder, grab):
    file_id = registered(db, folder, "a.jpg")
    client = make_app(db, thumbs_folder, grab)

    first = client.get(url(file_id))
    tag = first.headers["etag"]
    revalidated = client.get(url(file_id), headers={"If-None-Match": tag})

    assert first.headers["cache-control"] == "private, no-cache"
    assert revalidated.status_code == 304
    assert len(grab.calls) == 1


def test_two_requests_at_the_same_time_make_one_thumbnail(db, folder, thumbs_folder):
    slow = FakeGrab("write", delay=0.3)
    file_id = registered(db, folder, "a.jpg")
    cache = ThumbnailCache(str(thumbs_folder), grab=slow)
    file = FileRepository(db).get(file_id)
    results: list = []
    start = threading.Barrier(2)

    def ask() -> None:
        start.wait()
        results.append(cache.read_or_make(file))

    threads = [threading.Thread(target=ask) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(slow.calls) == 1
    assert len(results) == 2 and all(result is not None for result in results)
    assert results[0].data == results[1].data == JPEG


# ---- clearing missing files --------------------------------------------------------------------------------------------


def test_clearing_missing_files_removes_their_thumbnails_and_keeps_the_others(db, folder, thumbs_folder, grab):
    gone = registered(db, folder, "gone.jpg")
    kept = registered(db, folder, "kept.jpg", content=b"kept")
    client = make_app(db, thumbs_folder, grab)
    client.get(url(gone))
    client.get(url(kept))
    FileRepository(db).mark_missing([gone])

    response = client.delete(f"{API}/files/missing")

    assert response.status_code == 200
    assert response.json()["removed"] == 1
    assert len(jpgs(thumbs_folder)) == 1


def test_a_thumbnail_that_cannot_be_deleted_does_not_fail_the_clear(db, folder, thumbs_folder, grab, monkeypatch):
    gone = registered(db, folder, "gone.jpg")
    client = make_app(db, thumbs_folder, grab)
    client.get(url(gone))
    FileRepository(db).mark_missing([gone])
    real_unlink = os.unlink

    def refuse_thumbnails(path, *args, **kwargs):
        if str(thumbs_folder) in str(path):
            raise PermissionError("locked")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", refuse_thumbnails)

    response = client.delete(f"{API}/files/missing")

    assert response.status_code == 200
    assert response.json()["removed"] == 1
    assert client.get(f"{API}/files/missing/count").json()["count"] == 0


# ---- real pictures, truncated output, storage failures and locking ----------------------------------------------------


@requires_ffmpeg
def test_a_jpeg_still_is_taken_from_the_picture_itself(db, folder, thumbs_folder, tmp_path):
    subprocess.run(
        [_binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x480:rate=1", "-frames:v", "1", str(folder / "still.jpg")],
        check=True,
    )
    file_id = register(db, folder, "still.jpg", kind="image")
    client = make_client(db, thumbnails=ThumbnailCache(str(thumbs_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/jpeg"
    saved = tmp_path / "returned.jpg"
    saved.write_bytes(response.content)
    assert picture_size(saved) == "320x240"
    assert len(jpgs(thumbs_folder)) == 1


def test_a_truncated_jpeg_from_a_run_that_reports_success_is_never_served(db, folder, thumbs_folder):
    file_id = registered(db, folder, "a.jpg")
    client = make_app(db, thumbs_folder, FakeGrab("truncated"))

    response = client.get(url(file_id))

    assert response.status_code == 404
    assert leftovers(thumbs_folder) == []


class GatedGrab:
    """Makes every picture at once, except one from `blocked`, which waits until `release` is set."""

    def __init__(self, blocked: str) -> None:
        self.blocked = blocked
        self.started, self.release = threading.Event(), threading.Event()

    def __call__(self, source, at, target, *, width, pixel_format=None, output_options=()) -> bool:
        if source == self.blocked:
            self.started.set()
            self.release.wait(10)
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(JPEG)
        return True


def test_a_making_for_one_file_does_not_hold_up_a_cached_or_new_thumbnail_of_another(db, folder, thumbs_folder):
    cached_id = registered(db, folder, "cached.jpg")
    busy_id = registered(db, folder, "busy.jpg", content=b"busy")
    other_id = registered(db, folder, "other.jpg", content=b"other")
    repository = FileRepository(db)
    cached, busy, other = repository.get(cached_id), repository.get(busy_id), repository.get(other_id)
    grab = GatedGrab(blocked=f"file:{busy.path}")
    cache = ThumbnailCache(str(thumbs_folder), grab=grab)
    assert cache.read_or_make(cached) is not None  # kept before the gate is in use
    making = threading.Thread(target=cache.read_or_make, args=(busy,))
    making.start()
    try:
        assert grab.started.wait(5), "the making of the busy file never started"
        for name, file in (("cached", cached), ("other", other)):
            answers: list = []
            asker = threading.Thread(target=lambda file=file: answers.append(cache.read_or_make(file)))
            asker.start()
            asker.join(timeout=5)
            assert not asker.is_alive(), f"the {name} file waited behind the making of another file"
            assert answers and answers[0] is not None
    finally:
        grab.release.set()
        making.join(timeout=10)


@pytest.mark.parametrize("failing", ["makedirs", "replace"])
def test_a_failure_to_store_the_thumbnail_gives_404_and_no_temporary_file(db, folder, thumbs_folder, monkeypatch, failing):
    file_id = registered(db, folder, "a.jpg")

    def refuse(*args, **kwargs):
        raise PermissionError("the thumbnail folder cannot be written")

    monkeypatch.setattr(os, failing, refuse)
    client = make_app(db, thumbs_folder, FakeGrab("write"))

    response = client.get(url(file_id))

    assert response.status_code == 404
    assert leftovers(thumbs_folder) == []
