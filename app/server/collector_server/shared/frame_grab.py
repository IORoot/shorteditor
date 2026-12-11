from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence

from collector_server.shared.ffmpeg import _binary


def grab_frame(
    source: str, at: str, target: str, *, width: int, pixel_format: str | None = None, output_options: Sequence[str] = (),
) -> bool:
    """Writes one frame of `source` at `at` seconds as a JPEG at `target`, scaled to `width` with the height kept in proportion.
    `source` is the input exactly as ffmpeg should read it, and `at` is passed to ffmpeg as given. `pixel_format` and
    `output_options` are added to the filter and before the output file. Returns whether the target file exists afterwards,
    so an earlier file at the target counts even when this run fails."""
    os.makedirs(os.path.dirname(target), exist_ok=True)
    filters = f"scale={width}:-2" + (f",format={pixel_format}" if pixel_format else "")
    subprocess.run(
        [_binary("ffmpeg"), "-v", "error", "-y", "-ss", at, "-i", source, "-frames:v", "1", "-vf", filters, *output_options, target],
        capture_output=True, timeout=120, check=False,
    )
    return os.path.isfile(target)
