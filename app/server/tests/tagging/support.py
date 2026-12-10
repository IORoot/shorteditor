from __future__ import annotations

import base64
import os
import shutil
import struct
import subprocess
import tempfile
import uuid
import zlib
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.shared.clock import SystemClock
from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.shared.worker import LocalWorker
from collector_server.tagging.api import build_tagging_router
from collector_server.tagging.apple_vision import AppleAvailability
from collector_server.tagging.file_repository import FileRepository
from collector_server.tagging.folder_repository import TaggingFolderRepository
from collector_server.shared.openrouter import VisionModel
from collector_server.tagging.missing_files import MissingFiles
from collector_server.tagging.model_catalog import ModelCatalog
from collector_server.tagging.options_repository import TaggingOptionsRepository
from collector_server.tagging.proposal_queue import ProposalQueue
from collector_server.tagging.proxy_cache import ProxyCache
from collector_server.tagging.review_queue import ReviewQueue
from collector_server.tagging.run_manager import RunManager
from collector_server.tagging.tag_repository import TagRepository
from collector_server.tagging.tagger import Tagger
from collector_server.tagging.unused_tags import UnusedTags


class FakeSend:
    """Stands in for the OpenRouter client: records each request and answers with the text it was given."""

    def __init__(self, answer: str = "[]", error: Exception | None = None, finish: str = "stop") -> None:
        self.answer = answer
        self.error = error
        self.finish = finish
        self.calls: list[tuple[str, list[dict], str]] = []

    def __call__(self, model: str, messages: list[dict], key: str) -> tuple[str, str]:
        self.calls.append((model, messages, key))
        if self.error:
            raise self.error
        return self.answer, self.finish

    def prompt_text(self) -> str:
        return self.calls[-1][1][0]["content"][0]["text"]

    def image_url(self) -> str:
        return self.calls[-1][1][0]["content"][1]["image_url"]["url"]

    def video_url(self) -> str:
        return self.calls[-1][1][0]["content"][1]["video_url"]["url"]


class FakeApple:
    """Stands in for Apple Vision: answers each image with the next list of (label, confidence) it was given (the last one again when they run out)."""

    def __init__(self, *answers: list[tuple[str, float]], available: bool = True, reason: str | None = None, error: Exception | None = None) -> None:
        self.answers = list(answers) or [[]]
        self.is_available = available
        self.reason = reason
        self.error = error
        self.calls: list[str] = []  # the image path of each call
        self.seen_as_files: list[bool] = []  # whether the image was a real file when it was classified

    def availability(self) -> AppleAvailability:
        return AppleAvailability(available=self.is_available, reason=None if self.is_available else self.reason or "Apple Vision runs on macOS only")

    def classify(self, image_path: str) -> list[tuple[str, float]]:
        self.calls.append(image_path)
        self.seen_as_files.append(os.path.isfile(image_path) and os.path.getsize(image_path) > 0)
        if self.error:
            raise self.error
        return self.answers[min(len(self.calls) - 1, len(self.answers) - 1)]


def make_client(
    db, send: FakeSend | None = None, *, key: str | None = "test-key", model: str = "some/model", tags: TagRepository | None = None, models: ModelCatalog | None = None,
    proxy_folder: Path | str | None = None, ffmpeg: FfmpegRunner | None = None, tag: Callable[[int], object] | None = None, apple: FakeApple | None = None,
) -> TestClient:
    """The Tagging API over a database. proxy_folder is where proxies are kept (a new folder name in the temporary folder when not given, made only if a proxy is).
    The run manager is on client.app.state.runs, with no threads started: tests step it by hand or start its threads themselves.
    tag stands in for the tagger the runs use (the real tagger when not given)."""
    folders, files, tags, options = TaggingFolderRepository(db), FileRepository(db), tags or TagRepository(db), TaggingOptionsRepository(db)
    clock = SystemClock()
    ffmpeg = ffmpeg or FfmpegRunner(LocalWorker(), lambda line: None)
    proxies = ProxyCache(str(proxy_folder or os.path.join(tempfile.gettempdir(), f"proxies-{uuid.uuid4().hex}")), db)  # a folder made only when a proxy is
    proposals = ProposalQueue(db, tags, proxies=proxies)
    tagger = Tagger(files, tags, proposals, options, clock, ffmpeg, proxies, send=send or FakeSend(), key=lambda: key, model=lambda: model, apple=apple or FakeApple())
    runs = RunManager(db, options, tag or tagger.tag, clock, current_stamps=tagger.current_stamps, poll_seconds=0.02, shutdown_seconds=0.5)
    app = FastAPI()
    app.state.runs = runs
    app.state.tagger = tagger
    catalog = models or ModelCatalog(lambda: [VisionModel(id="offline/model", name="Offline")], clock)
    app.include_router(build_tagging_router(folders, files, tags, options, tagger, clock, catalog, ReviewQueue(db, proxies=proxies), proposals, proxies, runs, MissingFiles(db, proxies), UnusedTags(db)))
    return TestClient(app)


def write_png(path: Path, width: int, height: int) -> Path:
    """A real PNG of one flat colour, made without any image library."""
    row = b"\x00" + b"\x20\x80\xc0" * width
    raw = zlib.compress(row * height)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", raw) + chunk(b"IEND", b""))
    return path


def convert(source: Path, target: Path) -> Path:
    """The same picture in another format, made with the local ffmpeg."""
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-frames:v", "1", str(target)], check=True)
    return target


def register(db, folder: Path, name: str, kind: str = "image", fingerprint: str | None = None) -> int:
    """A registered file, as a scan would leave it."""
    folders = TaggingFolderRepository(db)
    existing = [f for f in folders.list() if f.path == str(folder)]
    folder_id = existing[0].id if existing else folders.add(str(folder)).id
    added = FileRepository(db).add(
        fingerprint=fingerprint or f"fp-{name}", path=str(folder / name), folder_id=folder_id, size=1, kind=kind, first_seen_at="2026-12-10T10:00:00+00:00"  # type: ignore[arg-type]
    )
    return added.id


FFMPEG_INSTALLED = shutil.which("ffmpeg") is not None or os.path.exists("/opt/homebrew/bin/ffmpeg")
requires_ffmpeg = pytest.mark.skipif(not FFMPEG_INSTALLED, reason="ffmpeg not installed")


def make_ramp_video(path: Path, seconds: int = 10, size: str = "64x48") -> Path:
    """A small real video whose picture gets brighter the further through it you are, so a frame shows when in the video it came from."""
    brightness = f"format=gray,geq=lum='255*T/{seconds}',format=yuv420p"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s={size}:r=10:d={seconds}", "-vf", brightness, "-g", "5", str(path)],
        check=True,
    )
    return path


def brightness_of(data_url: str, tmp_path: Path) -> int:
    """The average brightness (0 to 255) of a JPEG data URL's picture."""
    source = tmp_path / "brightness.jpg"
    source.write_bytes(base64.b64decode(data_url.split(",", 1)[1]))
    raw = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(source), "-vf", "scale=1:1", "-pix_fmt", "gray", "-f", "rawvideo", "-"], check=True, capture_output=True
    ).stdout
    return raw[0]
