"""The video the AI test modal previews. Only .mp4 and .mov files inside the batches' input and output folders, or the folder the
file picker browses, are served. Paths are resolved first, so a symlink that points out of an allowed folder is refused."""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

from .models import Batch

PREVIEW_SUFFIXES = (".mp4", ".mov")  # matched without regard to case


class PreviewRefused(Exception):
    """The path is not a video, or lies outside the folders the preview may serve."""


class PreviewMissing(Exception):
    """The path is allowed but is a folder or has no file."""


def preview_roots(batches: Iterable[Batch], browse_root: str) -> list[str]:
    """The folders a preview may serve: each batch's input and output folder, and the folder the picker opens on."""
    roots = [folder for batch in batches for folder in (batch.input_folder, batch.output_root)]
    return [root for root in [*roots, browse_root] if root]


def preview_path(path: str, roots: list[str]) -> str:
    """The resolved path of a video inside one of the roots. Raises PreviewRefused, or PreviewMissing for a folder or a missing file."""
    if not os.path.isabs(path):
        raise PreviewRefused("Path must be absolute")
    real = os.path.realpath(path)
    if not real.lower().endswith(PREVIEW_SUFFIXES):
        raise PreviewRefused("Only .mp4 and .mov files can be previewed")
    if not any(_inside(real, os.path.realpath(root)) for root in roots):
        raise PreviewRefused("The video is outside the folders the preview can read")
    if not os.path.isfile(real):
        raise PreviewMissing("Video not found")
    return real


def _inside(path: str, root: str) -> bool:
    """A whole-component test: "/clips2/a.mp4" is not inside "/clips"."""
    return Path(path).is_relative_to(root)
