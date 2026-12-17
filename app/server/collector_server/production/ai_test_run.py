"""The AI test modal's run: the Detect action on one whole video, on this computer, with nothing written to batches, cards or logs.
It reuses the Detect action's run, so a test gives what a pipeline run with the same settings would give."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from typing import Literal

from pydantic import Field

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.errors import InvalidInputError
from collector_server.shared.ffmpeg import FfmpegError, FfmpegRunner
from collector_server.shared.worker import LocalWorker

from .ai_detect_log import ai_detect_record
from .ai_proxy import AiProxies
from .pieces import Piece, PiecesData
from .proxy_cache import ProxyCache
from .stage_api import DEFAULT_AI_MODEL, StageContext, StageError
from .stages.detect_action import STAGE, DetectSettings, check_variables


TEST_RUN_FOLDER = 0  # the proxy cache folder for test runs, which have no batch. Batch ids start at 1, so no batch has this folder.


class AiTestRequest(CamelModel):
    video: str = Field(min_length=1, max_length=1000)  # an absolute path on this computer (the NAS)
    model: str = Field(DEFAULT_AI_MODEL, min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=4000)
    settings: DetectSettings = Field(default_factory=DetectSettings)


class AiTestResult(CamelModel):
    video: str
    duration: float | None = None  # the video's length in seconds, when it could be read
    intervals: list[list[float]] = Field(default_factory=list)  # the proposed clips, in seconds from the start of the video
    calls: list[dict] = Field(default_factory=list)  # one entry per model call, in the AI detect log's shape
    cut_points: Literal["use_stored", "always_send"] = "always_send"  # the cut points used: a test run always sends the clip to the model
    error: str | None = None


def video_duration(path: str) -> float:
    """The length of the video in seconds, read on this computer."""
    return FfmpegRunner(LocalWorker(), lambda line: None).duration(path)


class AiTestRunner:
    """Runs a test. The key is read at each run from Settings, and is only ever given to the model call."""

    def __init__(self, ai_key: Callable[[], str | None], proxies: ProxyCache | None = None) -> None:
        self._ai_key = ai_key
        self._proxies = proxies  # where proxy mode keeps its encoded proxies; None makes proxy mode refuse

    def run(self, request: AiTestRequest) -> AiTestResult:
        """Raises InvalidInputError for a video that is not there, and StageError for an unknown variable in the prompt, before any call.
        Anything that fails after that is returned in the result's error, with the calls made so far."""
        if not os.path.isabs(request.video) or not os.path.isfile(request.video):
            raise InvalidInputError(f"Video not found: {request.video}")
        settings = request.settings.model_copy(update={"prompt": request.prompt, "cut_points": "always_send", "use_stored_once": False, "resend": []})
        check_variables(settings)
        result = AiTestResult(video=request.video, cut_points=settings.cut_points)
        ctx: StageContext | None = None
        try:
            duration = video_duration(request.video)
            result.duration = duration
            piece = Piece(clip=request.video, clip_duration=duration)
            with tempfile.TemporaryDirectory() as work:
                ctx = self._context(request, work)
                found = STAGE.run(PiecesData(items=[piece]), settings, ctx)
            result.intervals = [[item.start, item.end] for item in found.items]
        except (StageError, FfmpegError, ValueError) as error:  # ValueError covers a video with no length
            result.error = str(error)
        finally:
            if ctx is not None:
                result.calls = [ai_detect_record(call) for call in ctx.ai_calls]
        return result

    def _context(self, request: AiTestRequest, work: str) -> StageContext:
        """The stage context for one test: no cache root, so nothing is saved. Its log lines are not kept."""
        proxies = None if self._proxies is None else AiProxies(self._proxies, TEST_RUN_FOLDER, LocalWorker())
        return StageContext(os.path.dirname(request.video), work, work, FfmpegRunner(LocalWorker(), lambda line: None), lambda line: None,
                            ai_key=(self._ai_key() or "").strip() or None, ai_model=request.model, ai_proxies=proxies)
