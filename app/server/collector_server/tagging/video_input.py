from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import TypeVar

from collector_server.shared.ffmpeg import FfmpegError, FfmpegRunner

from .image_input import ImageUnreadable, resized_jpeg_data_url

T = TypeVar("T")
LAST_FRAME_END_MARGIN = 0.05  # seconds: a frame at "the very end" is taken this far inside the video
LAST_FRAME_RETRY_BACK = 0.5  # seconds: the last frame is tried this much earlier when the end gives no picture


class VideoUnreadable(Exception):
    """The video could not be opened, or no frame could be taken from it. The message is for the user."""


class NoFrameTaken(VideoUnreadable):
    """The video opened, but a frame could not be taken at one of the moments."""


class VideoHasNoPicture(VideoUnreadable):
    """The file has no video stream (for example sound only), so there is nothing to take a frame from."""


class VideoHasNoLength(VideoUnreadable):
    """The video's length is zero, so there is nowhere to take a frame from."""


def video_duration(ffmpeg: FfmpegRunner, path: str) -> float:
    """The video's length in seconds. Raises VideoUnreadable when it cannot be read, VideoHasNoPicture when the file has no video stream, VideoHasNoLength when it is not above zero."""
    try:
        has_picture = ffmpeg.has_video(path)
        duration = ffmpeg.duration(path) if has_picture else 0.0
    except (FfmpegError, OSError) as error:
        raise VideoUnreadable(path) from error
    if not has_picture:
        raise VideoHasNoPicture(path)
    if not math.isfinite(duration):
        raise VideoUnreadable(path)
    if duration <= 0:
        raise VideoHasNoLength(path)
    return duration


def spread_frame_times(duration: float, count: int) -> list[float]:
    """The moments (seconds, in time order) of count frames taken across the video: the middle of each of count equal segments,
    which keeps clear of the first and last instants, where a video is often black."""
    return [(index + 0.5) / count * duration for index in range(count)]


def single_frame_time(duration: float, position: float) -> float:
    """The moment of the frame position percent of the way through the video, kept inside the video."""
    return max(0.0, min(duration * position / 100.0, duration - min(LAST_FRAME_END_MARGIN, duration / 2)))


def take_frames(times: Sequence[float], take: Callable[[float], T]) -> list[T]:
    """take(moment) for each moment, in the same order. take raises ImageUnreadable when it cannot get a frame.
    Raises NoFrameTaken when any frame cannot be taken: a video is never tagged from some of its frames.
    The last frame is tried once a little earlier too, as a video's stated length can run past its last picture."""
    taken: list[T] = []
    for index, moment in enumerate(times):
        is_last = index == len(times) - 1
        attempts = [moment, max(0.0, moment - LAST_FRAME_RETRY_BACK)] if is_last else [moment]
        for attempt in attempts:
            try:
                taken.append(take(attempt))
                break
            except ImageUnreadable:
                continue
        else:
            raise NoFrameTaken(f"{len(taken)} of {len(times)} frames")
    return taken


def frame_urls(ffmpeg: FfmpegRunner, path: str, times: Sequence[float], max_edge: int) -> list[str]:
    """The frame at each moment as a JPEG data URL (longest edge at most max_edge), in the same order. Raises NoFrameTaken (see take_frames)."""
    return take_frames(times, lambda moment: resized_jpeg_data_url(ffmpeg, path, max_edge, at_seconds=moment))
