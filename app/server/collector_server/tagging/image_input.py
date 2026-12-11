from __future__ import annotations

import base64
import os
import tempfile
from collections.abc import Callable
from typing import TypeVar

from collector_server.shared.ffmpeg import FfmpegError, FfmpegRunner


T = TypeVar("T")


class ImageUnreadable(Exception):
    """The image could not be opened or converted."""


def with_resized_jpeg(ffmpeg: FfmpegRunner, path: str, max_edge: int, use: Callable[[str], T], *, at_seconds: float | None = None) -> T:
    """Calls use with the path of the image as a JPEG file whose longest edge is at most max_edge, and returns what it returns.
    An image already that small keeps its size. For a video, at_seconds picks the moment whose frame is taken (a fast seek, so it lands on the first frame at or after it).

    The resized copy exists only in a temporary folder that is deleted before this returns. Raises ImageUnreadable when it cannot be made."""
    if not os.path.isfile(path):
        raise ImageUnreadable(path)
    with tempfile.TemporaryDirectory(prefix="tagging-") as folder:
        target = os.path.join(folder, "image.jpg")
        # Bounding both edges by max_edge keeps the shape, and never grows an image that is already smaller.
        scale = f"scale=w='min(iw,{max_edge})':h='min(ih,{max_edge})':force_original_aspect_ratio=decrease"
        try:
            seek = [] if at_seconds is None else ["-ss", f"{at_seconds:.3f}"]  # before -i, so the video is not read up to that point
            ffmpeg.run([*seek, "-i", f"file:{path}", "-vf", scale, "-frames:v", "1", "-q:v", "3", target])
        except (FfmpegError, OSError) as error:
            raise ImageUnreadable(path) from error
        return use(target)


def resized_jpeg_data_url(ffmpeg: FfmpegRunner, path: str, max_edge: int, *, at_seconds: float | None = None) -> str:
    """The image as a JPEG data URL (see with_resized_jpeg for the size and at_seconds)."""

    def encode(target: str) -> str:
        try:
            with open(target, "rb") as handle:
                data = handle.read()
        except OSError as error:
            raise ImageUnreadable(path) from error
        return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")

    return with_resized_jpeg(ffmpeg, path, max_edge, encode, at_seconds=at_seconds)
