from __future__ import annotations

from collections.abc import Callable, Sequence

from collector_server.shared.frame_grab import run_grab

from .file_repository import TaggedFile
from .picture_cache import PictureCache

THUMB_WIDTH = 320  # pixels; the height follows the picture's shape
VIDEO_SECONDS: tuple[str | None, ...] = ("1", "0")  # a video's frame one second in, else its first frame (a clip shorter than a second), as production does
IMAGE_SECONDS: tuple[str | None, ...] = (None,)  # an image is one frame: it is read as it is, with no seek (ffmpeg writes nothing when it seeks into a still)

GrabFrame = Callable[..., bool]


class ThumbnailCache(PictureCache):
    """The thumbnails of tagged files: pictures 320 pixels wide, kept in the thumbnail folder (see PictureCache)."""

    def __init__(self, folder: str, grab: GrabFrame = run_grab) -> None:
        super().__init__(folder)
        self._grab = grab

    def _attempts(self, file: TaggedFile) -> Sequence[str | None]:
        return VIDEO_SECONDS if file.kind == "video" else IMAGE_SECONDS

    def _write(self, file: TaggedFile, at: str | None, target: str) -> bool:
        return self._grab(f"file:{file.path}", at, target, width=THUMB_WIDTH, pixel_format="yuvj420p", output_options=("-strict", "unofficial"))
