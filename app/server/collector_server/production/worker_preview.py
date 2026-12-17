from __future__ import annotations

import base64
import posixpath
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from collector_server.shared.worker import Worker
from collector_server.shared.worker_listing import WorkerFolderMissing, list_folder
from .thumbnail import VIDEO_ENDINGS

# Runs on the worker: prints a picture file as base64 lines ("data: ..."), then removes it. A terminal would
# mangle raw bytes, so the picture travels as text. A missing file prints "error: missing" and exits 2.
READ_PICTURE_SCRIPT = """
import base64, os, sys
try:
    with open(sys.argv[1], "rb") as file:
        data = file.read()
except OSError:
    print("error: missing")
    sys.exit(2)
try:
    os.remove(sys.argv[1])
except OSError:
    pass
text = base64.b64encode(data).decode()
for start in range(0, len(text), 4096):
    print("data: " + text[start:start + 4096])
"""
DATA_PREFIX = "data: "
PICTURE_FOLDER = "/tmp"  # the worker's scratch folder; the picture lives there for one request
PROXY_HEIGHT = 360
STRIP_FRAMES = 12  # frames in a clip's strip
STRIP_FRAME_WIDTH = 160


@dataclass(frozen=True)
class RemoteClip:
    path: str  # on the worker
    size: int
    modified: float

    @property
    def fingerprint(self) -> str:
        """Changes when the clip changes, so a changed clip gives a new picture."""
        return f"{self.size}|{self.modified}"


def frame_on_worker(worker: Worker, source: str, at: str, *, width: int, pixel_format: str | None = None, output_options: Sequence[str] = ()) -> bytes | None:
    """One frame of `source` (a path on the worker) at `at` seconds, as JPEG bytes made by the worker's ffmpeg.
    The clip is never copied: only the picture comes back. None when ffmpeg could not take a frame.
    An unreachable worker raises WorkerUnreachable."""
    target = _scratch(".jpg")
    filters = f"scale={width}:-2" + (f",format={pixel_format}" if pixel_format else "")
    argv = ["ffmpeg", "-v", "error", "-y", "-ss", at, "-i", source, "-frames:v", "1", "-vf", filters, *output_options, target]
    if worker.run(argv, lambda line: None) != 0:
        return None
    return take_file_on_worker(worker, target)


def take_file_on_worker(worker: Worker, target: str) -> bytes | None:
    """The bytes of a file on the worker, which is removed once read. None when it is missing."""
    lines: list[str] = []
    if worker.run(["python3", "-c", READ_PICTURE_SCRIPT, target], lines.append) != 0:
        return None
    text = "".join(line[len(DATA_PREFIX):] for line in lines if line.startswith(DATA_PREFIX))
    return base64.b64decode(text) if text else None


def _scratch(suffix: str) -> str:
    return posixpath.join(PICTURE_FOLDER, f"shorteditor-preview-{uuid.uuid4().hex}{suffix}")


def proxy_recipe(source: str, target: str, height: int, crf: int, fps: float | None = None) -> list[str]:
    """The ffmpeg arguments, after the program name, that make an MP4 proxy of `source` at `target`: scaled to `height`, optionally
    at a frame rate, H.264 at `crf`, AAC audio. The one recipe for every proxy the app makes."""
    video = f"scale=-2:{height}" + (f",fps={fps:g}" if fps is not None else "")
    return ["-v", "error", "-y", "-i", source, "-vf", video, "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
            "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", target]


def proxy_on_worker(worker: Worker, source: str) -> bytes | None:
    """A low-resolution copy of `source` (a path on the worker) made by the worker's ffmpeg, as MP4 bytes, for scrubbing.
    None when ffmpeg could not make it. An unreachable worker raises WorkerUnreachable."""
    target = _scratch(".mp4")
    argv = ["ffmpeg", *proxy_recipe(source, target, PROXY_HEIGHT, crf=32)]
    return take_file_on_worker(worker, target) if worker.run(argv, lambda line: None) == 0 else None


def strip_on_worker(worker: Worker, source: str, length: float) -> bytes | None:
    """One JPEG of STRIP_FRAMES frames spread evenly over the clip, side by side, made by the worker's ffmpeg.
    None when the clip has no length or ffmpeg failed."""
    if length <= 0:
        return None
    target = _scratch(".jpg")
    filters = f"fps={STRIP_FRAMES / length:.6f},scale={STRIP_FRAME_WIDTH}:-2,tile={STRIP_FRAMES}x1"
    argv = ["ffmpeg", "-v", "error", "-y", "-i", source, "-vf", filters, "-frames:v", "1", target]
    return take_file_on_worker(worker, target) if worker.run(argv, lambda line: None) == 0 else None


def clip_length_on_worker(worker: Worker, path: str) -> float:
    """The clip's length in seconds as the worker's ffprobe reads it, or 0 when it cannot be read."""
    lines: list[str] = []
    code = worker.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], lines.append)
    if code != 0:
        return 0.0
    for line in reversed(lines):
        try:
            return max(float(line.strip()), 0.0)
        except ValueError:
            continue
    return 0.0


def videos_on_worker(worker: Worker, folder: str) -> list[RemoteClip]:
    """Every video under the folder on the worker, subfolders included, in scan order (sorted by full path).
    Hidden files and folders are skipped. A folder the worker cannot read raises WorkerFolderMissing."""
    found: list[RemoteClip] = []

    def walk(path: str, top: bool) -> None:
        try:
            listing = list_folder(worker, path)
        except WorkerFolderMissing:
            if top:
                raise
            return  # a subfolder that vanished or cannot be opened is skipped, as the local scan does
        found.extend(RemoteClip(posixpath.join(path, f.name), f.size, f.modified) for f in listing.files
                     if not f.name.startswith(".") and f.name.lower().endswith(VIDEO_ENDINGS))
        for name in listing.folders:
            if not name.startswith("."):
                walk(posixpath.join(path, name), False)

    walk(folder, True)
    return sorted(found, key=lambda clip: clip.path)


def first_clip_on_worker(worker: Worker, folder: str, kept: Callable[[str], bool] | None = None) -> RemoteClip | None:
    """The first video the scan would take in the folder on the worker; `kept` applies the scan's own rules."""
    return next((clip for clip in videos_on_worker(worker, folder) if kept is None or kept(clip.path)), None)


def find_clip_on_worker(worker: Worker, folder: str, name: str) -> RemoteClip | None:
    """The first video in the folder on the worker, in scan order, whose file name is this one."""
    return next((clip for clip in videos_on_worker(worker, folder) if posixpath.basename(clip.path) == name), None)
