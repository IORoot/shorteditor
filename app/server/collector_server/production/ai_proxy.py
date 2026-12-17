"""The low-resolution proxy of a clip that the AI detect stage sends to the model, encoded once per clip per setting."""

from __future__ import annotations

import os
import posixpath
import shutil
import uuid
from dataclasses import dataclass
from typing import Literal, get_args

from collector_server.shared.errors import InvalidInputError
from collector_server.shared.ffmpeg import FfmpegError
from collector_server.shared.worker import LocalWorker, Worker
from .proxy_cache import AI_PROXY, ProxyCache
from .worker_preview import proxy_recipe, take_file_on_worker

ProxyHeight = Literal[240, 360, 480, 720]
HEIGHTS: tuple[int, ...] = get_args(ProxyHeight)
CRF_RANGE = (18, 40)
FPS_RANGE = (1, 2)  # the model samples at 2 fps for 720p and below, so a higher rate only adds file size
DEFAULT_HEIGHT, DEFAULT_CRF, DEFAULT_FPS = 720, 32, 2.0
SCRATCH_FOLDER = "/tmp"  # where the encode is written, on the worker or this computer, until it is read back
_LINE_LIMIT = 500


@dataclass(frozen=True)
class AiProxies:
    """Where a card's AI proxies go: the cache they are kept in, the batch the card belongs to, and the worker that encodes the clip."""

    cache: ProxyCache
    batch_id: int
    worker: Worker


@dataclass(frozen=True)
class ProxySettings:
    height: int = DEFAULT_HEIGHT
    crf: int = DEFAULT_CRF
    fps: float = DEFAULT_FPS

    def __post_init__(self) -> None:
        if self.height not in HEIGHTS:
            raise InvalidInputError(f"The proxy height must be one of {', '.join(map(str, HEIGHTS))}, not {self.height}")
        if not CRF_RANGE[0] <= self.crf <= CRF_RANGE[1]:
            raise InvalidInputError(f"The proxy CRF must be from {CRF_RANGE[0]} to {CRF_RANGE[1]}, not {self.crf}")
        if not FPS_RANGE[0] <= self.fps <= FPS_RANGE[1]:
            raise InvalidInputError(f"The proxy frame rate must be from {FPS_RANGE[0]} to {FPS_RANGE[1]} fps, not {self.fps:g}")

    @property
    def key(self) -> str:
        """Names these settings in the cache, so each combination keeps its own file."""
        return f"h{self.height}-crf{self.crf}-fps{self.fps:g}"


def encode_ai_proxy(worker: Worker, source: str, settings: ProxySettings) -> bytes:
    """Encodes `source` (a path that `worker` can read) to an MP4 proxy at these settings and returns its bytes.
    The worker is the batch's SshWorker for a process_on_worker batch, so the clip is encoded where it is, and a
    LocalWorker otherwise. Raises FfmpegError when ffmpeg fails, and WorkerUnreachable when the worker cannot be reached."""
    local = isinstance(worker, LocalWorker)
    program = (shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg") if local else "ffmpeg"  # an SSH worker swaps in its own path
    target = posixpath.join(SCRATCH_FOLDER, f"shorteditor-ai-proxy-{uuid.uuid4().hex}.mp4")
    argv = [program, *proxy_recipe(source, target, settings.height, settings.crf, settings.fps)]
    tail: list[str] = []

    def keep(line: str) -> None:
        tail.append(line[:_LINE_LIMIT])
        del tail[:-5]

    code = worker.run(argv, keep)
    if code != 0:
        worker.run(["rm", "-f", target], lambda line: None)  # a part-written file is not left behind
        raise FfmpegError(code, tail)
    data = _take_local_output(target) if local else take_file_on_worker(worker, target)
    if not data:
        raise FfmpegError(code, ["ffmpeg made no output"])
    return data


def _take_local_output(target: str) -> bytes | None:
    """The encoded file's bytes on this computer, removed once read. None when it cannot be read."""
    try:
        with open(target, "rb") as file:
            data = file.read()
        os.remove(target)
        return data
    except OSError:
        return None


def ai_proxy_file(cache: ProxyCache, *, worker: Worker, batch_id: int, source: str, fingerprint: str, settings: ProxySettings) -> str:
    """THE function the Detect stage calls for a clip's proxy. Returns the path of the proxy kept for this clip at these settings,
    encoding it with encode_ai_proxy on `worker` only when it is not kept yet. `source` is the clip's path where `worker` reads it,
    and is also its cache key. An encode that fails raises rather than falling back to an older file."""
    found = cache.fetch(batch_id=batch_id, path=source, fingerprint=fingerprint, kind=AI_PROXY,
                        make=lambda: encode_ai_proxy(worker, source, settings), variant=settings.key)
    if found is None:
        raise FfmpegError(1, ["no proxy was kept"])
    return found
