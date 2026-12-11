from __future__ import annotations

import base64
import hashlib
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from collector_server.shared.ffmpeg import _binary
from collector_server.shared.frame_grab import run_grab
from collector_server.tagging import previews
from collector_server.tagging.file_repository import FileRepository
from collector_server.tagging.previews import PreviewCache
from collector_server.tagging.thumbnails import ThumbnailCache

from .support import brightness_of, make_client, make_ramp_video, register, requires_ffmpeg, write_png

API = "/api/tagging"
JPEG = b"\xff\xd8\xff\xe0" + b"fake-jpeg-bytes" * 20 + b"\xff\xd9"  # a whole JPEG as far as the cache can tell
PREVIEW_EDGE = 1600


class CountingGrab:
    """The real frame grab, counting its calls; delay holds each making, so two requests can overlap."""

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.calls: list[tuple[str, str | None]] = []
        self._lock = threading.Lock()

    def __call__(self, source, at, target, **options) -> bool:
        with self._lock:
            self.calls.append((source, at))
        if self.delay:
            time.sleep(self.delay)
        return run_grab(source, at, target, **options)


class FakeGrab:
    """Writes fixed bytes instead of running ffmpeg. outcome: "write" a whole JPEG, "fail" with no file, or "truncated" a JPEG cut short but reported as a clean run."""

    def __init__(self, outcome: str = "write", delay: float = 0.0) -> None:
        self.outcome, self.delay = outcome, delay
        self.calls: list[tuple[str, str | None]] = []
        self._lock = threading.Lock()

    def __call__(self, source, at, target, **options) -> bool:
        with self._lock:
            self.calls.append((source, at))
        if self.delay:
            time.sleep(self.delay)
        if self.outcome == "fail":
            return False
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        Path(target).write_bytes(JPEG if self.outcome == "write" else JPEG[:-2])
        return True


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "media"
    path.mkdir()
    return path


@pytest.fixture
def previews_folder(tmp_path):
    return tmp_path / "previews"


def make_app(db, previews_folder, grab):
    return make_client(db, previews=PreviewCache(str(previews_folder), grab=grab))


def registered(db, folder, name, *, kind="image", content=b"original-bytes"):
    (folder / name).write_bytes(content)
    return register(db, folder, name, kind=kind)


def url(file_id):
    return f"{API}/files/{file_id}/preview"


def jpgs(folder):
    return sorted(p.name for p in folder.glob("*.jpg")) if folder.exists() else []


def leftovers(folder):
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def picture_size(path) -> tuple[int, int]:
    text = subprocess.run(
        [_binary("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    width, height = text.split("x")
    return int(width), int(height)


def data_url(data: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


def make_jpeg(path: Path, width: int, height: int) -> Path:
    subprocess.run(
        [_binary("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size={width}x{height}", "-frames:v", "1", str(path)], check=True
    )
    return path


def make_split_video(path: Path, seconds: int = 6) -> Path:
    """White on the left half of the picture, black on the right, for the whole video (brightness only, so colour conversion does not matter)."""
    graph = f"color=c=white:s=32x48:d={seconds}[a];color=c=black:s=32x48:d={seconds}[b];[a][b]hstack"
    subprocess.run(
        [_binary("ffmpeg"), "-v", "error", "-y", "-filter_complex", graph, "-r", "10", "-pix_fmt", "yuv420p", str(path)], check=True
    )
    return path


def halves_of(data: bytes, tmp_path: Path) -> tuple[int, int]:
    """The average brightness (0 to 255) of the left and right halves of a JPEG."""
    source = tmp_path / "halves.jpg"
    source.write_bytes(data)
    raw = subprocess.run(
        [_binary("ffmpeg"), "-v", "error", "-i", str(source), "-vf", "scale=2:1", "-pix_fmt", "gray", "-f", "rawvideo", "-"], check=True, capture_output=True
    ).stdout
    return raw[0], raw[1]


# ---- pictures for images and videos ------------------------------------------------------------------------------------


@requires_ffmpeg
def test_a_jpeg_image_gives_a_jpeg_whose_longest_side_is_at_most_1600(db, folder, previews_folder, tmp_path):
    make_jpeg(folder / "big.jpg", 3000, 2000)
    file_id = register(db, folder, "big.jpg", kind="image")
    client = make_client(db, previews=PreviewCache(str(previews_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/jpeg"
    assert response.content[:3] == b"\xff\xd8\xff"
    saved = tmp_path / "preview.jpg"
    saved.write_bytes(response.content)
    width, height = picture_size(saved)
    assert max(width, height) == PREVIEW_EDGE
    assert (width, height) == (1600, 1066)  # the height kept in proportion


@requires_ffmpeg
def test_a_large_png_is_scaled_so_its_longest_side_is_1600(db, folder, previews_folder, tmp_path):
    write_png(folder / "wide.png", 2400, 1200)
    file_id = register(db, folder, "wide.png", kind="image")
    client = make_client(db, previews=PreviewCache(str(previews_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 200, response.text
    saved = tmp_path / "preview.jpg"
    saved.write_bytes(response.content)
    assert picture_size(saved) == (1600, 800)


@requires_ffmpeg
def test_a_video_preview_is_taken_from_three_seconds_in(db, folder, previews_folder, tmp_path):
    make_ramp_video(folder / "ramp.mp4", seconds=10)  # brightness rises across 10 seconds: about 76 at 3 s, about 127 at the middle
    file_id = register(db, folder, "ramp.mp4", kind="video")
    client = make_client(db, previews=PreviewCache(str(previews_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/jpeg"
    assert 60 <= brightness_of(data_url(response.content), tmp_path) <= 95


@requires_ffmpeg
def test_a_video_preview_shows_the_picture_and_not_a_black_frame(db, folder, previews_folder, tmp_path):
    make_split_video(folder / "split.mp4", seconds=6)  # white on the left, black on the right
    file_id = register(db, folder, "split.mp4", kind="video")
    client = make_client(db, previews=PreviewCache(str(previews_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 200, response.text
    left, right = halves_of(response.content, tmp_path)
    assert left > 200  # the white half is there, so the frame is not black
    assert right < 40  # and the black half is black: the picture's own layout, not a blank


@requires_ffmpeg
def test_a_video_shorter_than_a_second_still_gives_a_picture(db, folder, previews_folder, tmp_path):
    subprocess.run(
        [_binary("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=white:s=64x48:r=10:d=0.5", str(folder / "short.mp4")], check=True
    )
    file_id = register(db, folder, "short.mp4", kind="video")
    client = make_client(db, previews=PreviewCache(str(previews_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 200, response.text
    assert brightness_of(data_url(response.content), tmp_path) > 200


@requires_ffmpeg
def test_a_video_shorter_than_three_seconds_is_taken_from_its_middle(db, folder, previews_folder, tmp_path):
    make_ramp_video(folder / "two.mp4", seconds=2)  # about 127 at its middle (1 s); 3 s is past its end
    file_id = register(db, folder, "two.mp4", kind="video")
    client = make_client(db, previews=PreviewCache(str(previews_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 200, response.text
    assert 110 <= brightness_of(data_url(response.content), tmp_path) <= 145


# ---- caching -----------------------------------------------------------------------------------------------------------


@requires_ffmpeg
def test_a_second_request_is_served_from_the_cache_without_another_grab(db, folder, previews_folder):
    write_png(folder / "still.png", 640, 480)
    file_id = register(db, folder, "still.png", kind="image")
    grab = CountingGrab()
    client = make_app(db, previews_folder, grab)

    first = client.get(url(file_id))
    second = client.get(url(file_id))

    assert first.status_code == second.status_code == 200
    assert first.content == second.content
    assert len(grab.calls) == 1
    assert len(jpgs(previews_folder)) == 1


def test_a_changed_file_gets_a_new_preview_and_the_old_one_is_replaced(db, folder, previews_folder):
    file_id = registered(db, folder, "a.jpg", content=b"short")
    grab = FakeGrab()
    client = make_app(db, previews_folder, grab)
    client.get(url(file_id))
    (folder / "a.jpg").write_bytes(b"a much longer original than before")

    response = client.get(url(file_id))

    assert response.status_code == 200
    assert len(grab.calls) == 2
    assert len(jpgs(previews_folder)) == 1


def test_the_response_can_be_kept_but_is_checked_again_against_the_file(db, folder, previews_folder):
    file_id = registered(db, folder, "a.jpg")
    grab = FakeGrab()
    client = make_app(db, previews_folder, grab)

    first = client.get(url(file_id))
    revalidated = client.get(url(file_id), headers={"If-None-Match": first.headers["etag"]})

    assert first.headers["cache-control"] == "private, no-cache"
    assert revalidated.status_code == 304
    assert len(grab.calls) == 1


def test_two_requests_at_the_same_time_make_one_preview(db, folder, previews_folder):
    file_id = registered(db, folder, "a.jpg")
    grab = FakeGrab(delay=0.3)
    client = make_app(db, previews_folder, grab)
    results: list = []
    start = threading.Barrier(2)

    def ask() -> None:
        start.wait()
        results.append(client.get(url(file_id)))

    threads = [threading.Thread(target=ask) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(grab.calls) == 1
    assert [r.status_code for r in results] == [200, 200]
    assert results[0].content == results[1].content == JPEG


def test_a_truncated_cached_preview_is_not_served(db, folder, previews_folder):
    file_id = registered(db, folder, "a.jpg")
    client = make_app(db, previews_folder, FakeGrab("write"))
    first = client.get(url(file_id))
    cached = previews_folder / (first.headers["etag"].strip('"') + ".jpg")
    cached.write_bytes(JPEG[:-2])  # the start is there, the end marker is not

    failing = make_app(db, previews_folder, FakeGrab("fail"))
    assert failing.get(url(file_id)).status_code == 404  # the cut-short picture is not served

    repaired = make_app(db, previews_folder, FakeGrab("write"))
    response = repaired.get(url(file_id))
    assert response.status_code == 200
    assert response.content == JPEG  # a whole picture is made again in its place


# ---- not available -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("outcome", ["fail", "truncated"])
def test_a_grab_that_gives_no_whole_picture_gives_404_and_leaves_nothing(db, folder, previews_folder, outcome):
    file_id = registered(db, folder, "a.jpg")
    client = make_app(db, previews_folder, FakeGrab(outcome))

    response = client.get(url(file_id))

    assert response.status_code == 404
    assert response.json()["detail"]
    assert leftovers(previews_folder) == []


@requires_ffmpeg
def test_an_unreadable_video_gives_404_with_a_plain_message(db, folder, previews_folder):
    (folder / "broken.mp4").write_bytes(b"not a video")
    file_id = register(db, folder, "broken.mp4", kind="video")
    client = make_client(db, previews=PreviewCache(str(previews_folder)))

    response = client.get(url(file_id))

    assert response.status_code == 404
    assert response.json()["detail"]
    assert leftovers(previews_folder) == []


@pytest.mark.parametrize("how", ["flagged", "deleted"])
def test_a_missing_file_gives_404_without_running_ffmpeg(db, folder, previews_folder, how):
    file_id = registered(db, folder, "a.jpg")
    grab = FakeGrab()
    client = make_app(db, previews_folder, grab)
    if how == "flagged":
        FileRepository(db).mark_missing([file_id])
    else:
        os.remove(folder / "a.jpg")

    assert client.get(url(file_id)).status_code == 404
    assert grab.calls == []


def test_an_unknown_id_gives_404(db, folder, previews_folder):
    client = make_app(db, previews_folder, FakeGrab())

    assert client.get(url(999999)).status_code == 404


# ---- the request itself ------------------------------------------------------------------------------------------------


def test_the_endpoint_takes_no_path_from_the_client(db, folder, previews_folder):
    file_id = registered(db, folder, "a.jpg")
    grab = FakeGrab()
    client = make_app(db, previews_folder, grab)

    response = client.get(url(file_id), params={"path": "/etc/hosts"})

    assert response.status_code == 200
    assert grab.calls[0][0] == f"file:{folder / 'a.jpg'}"  # the path from the database, not the query


def test_a_path_in_place_of_an_id_is_not_served(db, folder, previews_folder):
    registered(db, folder, "a.jpg")
    grab = FakeGrab()
    client = make_app(db, previews_folder, grab)

    response = client.get(f"{API}/files/%2Fetc%2Fhosts/preview")

    assert response.status_code in (404, 422)
    assert grab.calls == []


@requires_ffmpeg
def test_the_original_file_keeps_its_bytes_and_modification_time(db, folder, previews_folder):
    write_png(folder / "still.png", 640, 480)
    file_id = register(db, folder, "still.png", kind="image")
    before = (hashlib.sha256((folder / "still.png").read_bytes()).hexdigest(), os.stat(folder / "still.png").st_mtime_ns)
    client = make_client(db, previews=PreviewCache(str(previews_folder)))

    client.get(url(file_id))

    after = (hashlib.sha256((folder / "still.png").read_bytes()).hexdigest(), os.stat(folder / "still.png").st_mtime_ns)
    assert after == before
    assert sorted(p.name for p in folder.iterdir()) == ["still.png"]  # nothing written beside the original


def test_clearing_missing_files_removes_their_previews_and_keeps_the_others(db, folder, previews_folder):
    gone = registered(db, folder, "gone.jpg")
    kept = registered(db, folder, "kept.jpg", content=b"kept")
    client = make_app(db, previews_folder, FakeGrab())
    client.get(url(gone))
    client.get(url(kept))
    FileRepository(db).mark_missing([gone])

    response = client.delete(f"{API}/files/missing")

    assert response.status_code == 200
    assert len(jpgs(previews_folder)) == 1


# ---- links on the way to the file, and the length probe ---------------------------------------------------------------

ROUTES = ["preview", "thumbnail"]


def both_routes(db, tmp_path, grab):
    """One client with the preview and the thumbnail routes, both made by the same grab."""
    return make_client(db, previews=PreviewCache(str(tmp_path / "previews"), grab=grab), thumbnails=ThumbnailCache(str(tmp_path / "thumbnails"), grab=grab))


def route_url(route, file_id):
    return f"{API}/files/{file_id}/{route}"


@pytest.mark.parametrize("route", ROUTES)
def test_a_link_in_the_folder_to_a_video_outside_it_gives_404_and_ffmpeg_never_runs(db, folder, tmp_path, route):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "film.mp4").write_bytes(b"the outside film")
    os.symlink(outside / "film.mp4", folder / "link.mp4")
    file_id = register(db, folder, "link.mp4", kind="video")
    grab = FakeGrab()

    response = both_routes(db, tmp_path, grab).get(route_url(route, file_id))

    assert response.status_code == 404
    assert grab.calls == []


@pytest.mark.parametrize("route", ROUTES)
def test_a_link_in_the_folder_to_a_video_inside_it_gives_404_and_ffmpeg_never_runs(db, folder, tmp_path, route):
    (folder / "real.mp4").write_bytes(b"the inside film")
    os.symlink(folder / "real.mp4", folder / "alias.mp4")
    file_id = register(db, folder, "alias.mp4", kind="video")
    grab = FakeGrab()

    response = both_routes(db, tmp_path, grab).get(route_url(route, file_id))

    assert response.status_code == 404
    assert grab.calls == []


@pytest.mark.parametrize("route", ROUTES)
def test_a_regular_image_still_gives_a_picture_on_both_routes(db, folder, tmp_path, route):
    file_id = registered(db, folder, "still.jpg")
    grab = FakeGrab()

    response = both_routes(db, tmp_path, grab).get(route_url(route, file_id))

    assert response.status_code == 200
    assert response.content == JPEG


@pytest.mark.parametrize("route", ROUTES)
def test_a_folder_reached_through_a_link_gives_404_and_ffmpeg_never_runs(db, tmp_path, route):
    real = tmp_path / "real"
    real.mkdir()
    (real / "still.jpg").write_bytes(b"original-bytes")
    linked = tmp_path / "linked"
    os.symlink(real, linked)
    file_id = register(db, linked, "still.jpg")
    grab = FakeGrab()

    response = both_routes(db, tmp_path, grab).get(route_url(route, file_id))

    assert response.status_code == 404
    assert grab.calls == []


def test_a_file_in_a_nested_folder_without_links_still_gives_a_picture(db, tmp_path):
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    (nested / "still.jpg").write_bytes(b"original-bytes")
    file_id = register(db, nested, "still.jpg")

    response = both_routes(db, tmp_path, FakeGrab()).get(route_url("preview", file_id))

    assert response.status_code == 200
    assert response.content == JPEG


@pytest.mark.parametrize(
    "error",
    [subprocess.TimeoutExpired(cmd="ffprobe", timeout=60), subprocess.CalledProcessError(1, "ffprobe"), FileNotFoundError("ffprobe")],
    ids=["timeout", "failed", "not-installed"],
)
def test_a_length_probe_that_fails_falls_back_to_the_first_frame_and_releases_the_lock(db, folder, previews_folder, error):
    file_id = registered(db, folder, "clip.mp4", kind="video", content=b"not really a video")

    def probe(path):
        raise error

    grab = FakeGrab()
    client = make_client(db, previews=PreviewCache(str(previews_folder), grab=grab, duration=probe))

    response = client.get(url(file_id))

    assert response.status_code == 200
    assert response.content == JPEG
    assert [at for _, at in grab.calls] == ["0"]
    for path in previews_folder.glob("*"):  # the picture is gone, so the next request makes it again: the lock from the first is free
        path.unlink()
    assert client.get(url(file_id)).status_code == 200


def test_the_length_probe_is_given_a_timeout(monkeypatch, tmp_path):
    seen: dict = {}

    def run(argv, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout="2.5\n", stderr="")

    monkeypatch.setattr(previews.subprocess, "run", run)

    assert previews._probe_duration(str(tmp_path / "clip.mp4")) == 2.5
    assert seen.get("timeout") is not None
