from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence

from collector_server.shared.ffmpeg import _binary


def run_grab(
    source: str, at: str | None, target: str, *, width: int, pixel_format: str | None = None, output_options: Sequence[str] = (),
) -> bool:
    """Runs ffmpeg to write one frame of `source` as a JPEG at `target`, scaled to `width` with the height kept in proportion. Returns whether
    ffmpeg exited with status zero; the target is not checked, so a caller that needs a whole picture must check the file itself.
    `at` is the seek in seconds, passed to ffmpeg as given before the input; None means no seek, so the frame is the input's first, which is
    how a still image must be read (ffmpeg writes nothing when it seeks into one). `source` is the input exactly as ffmpeg should read it.
    `pixel_format` and `output_options` are added to the filter and before the output file."""
    os.makedirs(os.path.dirname(target), exist_ok=True)
    filters = f"scale={width}:-2" + (f",format={pixel_format}" if pixel_format else "")
    seek = () if at is None else ("-ss", at)
    result = subprocess.run(
        [_binary("ffmpeg"), "-v", "error", "-y", *seek, "-i", source, "-frames:v", "1", "-vf", filters, *output_options, target],
        capture_output=True, timeout=120, check=False,
    )
    return result.returncode == 0


def grab_frame(
    source: str, at: str | None, target: str, *, width: int, pixel_format: str | None = None, output_options: Sequence[str] = (),
) -> bool:
    """Writes one frame of `source` as a JPEG at `target` (see run_grab for the arguments). Returns whether the target file exists afterwards,
    so an earlier file at the target counts even when this run fails."""
    run_grab(source, at, target, width=width, pixel_format=pixel_format, output_options=output_options)
    return os.path.isfile(target)
