"""What Production and Templates agree on, so neither imports the other."""
from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from .camel_model import CamelModel

Shape = Literal["9:16", "4:5", "1:1", "16:9"]

SHAPE_SIZE: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "4:5": (1080, 1350),
    "1:1": (1080, 1080),
    "16:9": (1920, 1080),
}


class TextLayer(CamelModel):
    kind: Literal["text"] = "text"
    text: str = ""
    x: float = 80
    y: float = 80
    width: float = 400
    height: float = 120
    color: str = "#ffffff"
    font_size: float = 64
    rotate: float = 0


class GridSettings(CamelModel):
    """Editor-only grid. Saved with the template; never drawn in a render."""

    visible: bool = False
    snap: bool = False
    columns_by: Literal["size", "count"] = "count"
    columns: float = 12
    rows_by: Literal["size", "count"] = "count"
    rows: float = 12
    margin: float = 0
    offset_x: float = 0
    offset_y: float = 0
    colour: str = "#3b82f6"
    opacity: float = 0.35


class SavedTemplate(CamelModel):
    id: int
    name: str
    shape: Shape
    layers: list[TextLayer] = []
    grid: GridSettings = GridSettings()


@runtime_checkable
class TemplateLibrary(Protocol):
    """The Template stage reaches templates only through this contract, given on the stage context."""

    def get(self, template_id: int) -> SavedTemplate | None: ...

    def draw_overlay(self, template: SavedTemplate, *, width: int, height: int, fps: float, seconds: float, out: str) -> None: ...


def lay_over_args(video: str, clip: str, out: str) -> list[str]:
    """FFmpeg options that lay the overlay clip over the video from its start, near lossless, with the sound copied."""
    # shortcut: the overlay's colours are converted for HD (BT.709) 8-bit video; read the video's own colour space when HDR or SD video needs it.
    graph = "[1:v]scale=out_color_matrix=bt709:out_range=tv,format=yuva420p[layer];[0:v][layer]overlay=eof_action=pass[picture]"
    return ["-i", video, "-i", clip, "-filter_complex", graph, "-map", "[picture]", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-c:a", "copy", out]


def shape_of(width: int, height: int) -> str:
    """The named shape of a picture, or its reduced ratio when it is none of the four."""
    for name, (shape_w, shape_h) in SHAPE_SIZE.items():
        if width * shape_h == height * shape_w:
            return name
    from math import gcd

    divisor = gcd(width, height) or 1
    return f"{width // divisor}:{height // divisor}"
