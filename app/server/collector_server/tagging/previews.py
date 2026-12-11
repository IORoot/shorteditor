from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence

from collector_server.shared.ffmpeg import _binary
from collector_server.shared.frame_grab import run_grab

from .file_repository import TaggedFile
from .picture_cache import PictureCache

PREVIEW_EDGE = 1600  # pixels: the longest side of a preview; a smaller picture is not enlarged
PREVIEW_SECONDS = 3.0  # a video's frame this far in; a video no longer than this gives the frame from its middle instead
FIRST_FRAME = "0"  # the fallback for a video whose frame cannot be taken at its chosen moment, or whose length cannot be read
PROBE_SECONDS = 60  # the most time the length probe may take; a probe that runs longer counts as no length

DurationOf = Callable[[str], float]
GrabFrame = Callable[..., bool]


def _probe_duration(path: str) -> float:
    """The file's length in seconds, as ffprobe reports it. Raises when there is none: ffprobe fails, cannot run, runs past PROBE_SECONDS, or says nothing usable."""
    text = subprocess.run(
        [_binary("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f"file:{path}"],
        capture_output=True, text=True, timeout=PROBE_SECONDS, check=True,
    ).stdout
    return float(text.strip())


class PreviewCache(PictureCache):
    """The previews of tagged files: a picture no larger than 1600 pixels on its longest side. An image is read as it is. A video's preview is one
    frame, at 3 seconds, or at the middle of the video when it is 3 seconds long or shorter. Kept in the preview folder (see PictureCache)."""

    def __init__(self, folder: str, grab: GrabFrame = run_grab, duration: DurationOf = _probe_duration) -> None:
        super().__init__(folder)
        self._grab, self._duration = grab, duration

    def _attempts(self, file: TaggedFile) -> Sequence[str | None]:
        if file.kind != "video":
            return (None,)
        try:
            length = self._duration(file.path)
        except (OSError, subprocess.SubprocessError, ValueError):  # no length can be read (ffprobe failed, could not run, ran too long, or said nothing usable): the first frame is the only moment to try
            return (FIRST_FRAME,)
        at = PREVIEW_SECONDS if length > PREVIEW_SECONDS else length / 2
        return (f"{at:.3f}", FIRST_FRAME)

    def _write(self, file: TaggedFile, at: str | None, target: str) -> bool:
        return self._grab(f"file:{file.path}", at, target, longest_edge=PREVIEW_EDGE, pixel_format="yuvj420p", output_options=("-strict", "unofficial"))
