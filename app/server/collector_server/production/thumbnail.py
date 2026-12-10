from __future__ import annotations

import os
import subprocess
from collections.abc import Callable

from collector_server.shared.ffmpeg import _binary

VIDEO_ENDINGS = (".mp4", ".mov")
THUMB_WIDTH = 640


def first_clip(folder: str, kept: Callable[[str], bool] | None = None) -> str | None:
    """The first video in the input folder, in the same order the scan stage uses. Hidden files are skipped.
    With `kept`, the first video that it accepts, so the picture can follow the scan's own rules."""
    found: list[str] = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        found += [os.path.join(root, name) for name in files if not name.startswith(".") and name.lower().endswith(VIDEO_ENDINGS)]
    for path in sorted(os.path.abspath(path) for path in found):
        if kept is None or kept(path):
            return path
    return None


def clip_length(path: str) -> float:
    """The clip's length in seconds, or 0 when it cannot be read."""
    result = subprocess.run(
        [_binary("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        capture_output=True, text=True, timeout=60, check=False,
    )
    try:
        return max(float(result.stdout.strip()), 0.0)
    except ValueError:
        return 0.0


def make_thumbnail(clip: str, target: str) -> bool:
    """Writes one frame as a small JPEG: a second in, or the first frame when the clip is shorter than that. Returns False when no frame could be taken."""
    os.makedirs(os.path.dirname(target), exist_ok=True)
    for at in ("1", "0"):
        subprocess.run(
            [_binary("ffmpeg"), "-v", "error", "-y", "-ss", at, "-i", clip, "-frames:v", "1", "-vf", f"scale={THUMB_WIDTH}:-2,format=yuvj420p", "-strict", "unofficial", target],
            capture_output=True, timeout=120, check=False,
        )
        if os.path.isfile(target):
            return True
    return False
