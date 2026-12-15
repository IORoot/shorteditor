from __future__ import annotations

from typing import Literal

from pydantic import Field

from collector_server.shared.camel_model import CamelModel

from ..pieces import Piece, PiecesData
from ..stage_api import BlockedError, StageContext

_EPSILON = 0.001
_SLIVER = 0.05
CHOICES = ["drop_shortest", "keep_first"]  # what Ask me offers; split is chosen in the stage's settings, not asked for


class LimitSettings(CamelModel):
    # A stored step that lacks a key runs with the model default, so the model defaults are the old behaviour (900 s, Ask me).
    # A new stage is created with the schema default (json_schema_extra), which is what the pipeline editor and template use: 600 s, split.
    max_seconds: float = Field(900.0, ge=1, allow_inf_nan=False, title="Max length (seconds)", description="The video is cut to this length. With split, each part is at most this long.", json_schema_extra={"default": 600.0})
    choice: Literal["drop_shortest", "keep_first", "split"] | None = Field(None, title="When it is over the limit", description="What to do when the batch is too long. Split cuts it into parts of the max length. Ask me stops the batch so you choose.", json_schema_extra={"default": "split"})
    trim_from: Literal["end", "start"] = Field("end", title="Keep first trims from", description="When the last clip is cut to fit, which end of it goes.")
    min_remainder_seconds: float = Field(30.0, ge=0, allow_inf_nan=False, title="Shortest last part (seconds)", description="With split, a final part shorter than this is dropped.")


def dropped_seconds(total: float, parts: list[list[Piece]]) -> float:
    """The seconds a split removed, to one decimal. The log and the stage details both use this, so they always agree."""
    return round(total - sum(sum(piece.length for piece in part) for part in parts), 1)


class LimitLength:
    key = "limit_length"
    title = "Limit length"
    description = "Stops the video going over a time limit. You choose what to drop when a batch runs long."
    settings_model = LimitSettings
    transitions = {"pieces": "pieces"}
    position = "any"

    def run(self, data: PiecesData, settings: LimitSettings, ctx: StageContext) -> PiecesData:
        total, limit = data.total, settings.max_seconds
        if total <= limit + _EPSILON:
            return data
        if settings.choice is None:
            raise BlockedError(f"The video is {total:.0f} s, {max(1, round(total - limit))} s over the {limit:.0f} s limit", list(CHOICES))
        if settings.choice == "split":
            return self._split(data.items, total, settings, ctx)
        items = self._drop_shortest(data.items, limit) if settings.choice == "drop_shortest" else list(data.items)
        result = self._keep_first(items, limit, settings.trim_from)
        ctx.log(f"Cut {total:.0f} s down to {result.total:.0f} s ({settings.choice.replace('_', ' ')})")
        return result

    @staticmethod
    def _split(items: list[Piece], total: float, settings: LimitSettings, ctx: StageContext) -> PiecesData:
        """Cut the pieces into consecutive parts of at most max_seconds, trimming a piece where a part ends. A last part shorter than
        min_remainder_seconds is dropped. Part 1 is the result's items; every part is in its parts."""
        limit = settings.max_seconds
        parts: list[list[Piece]] = [[]]
        used = 0.0
        overhang = 0.0  # seconds within the epsilon past a part's end, trimmed away: they are dropped, and logged
        for piece in items:
            rest: Piece | None = piece
            while rest is not None:
                if limit - used <= _EPSILON:
                    parts.append([])
                    used = 0.0
                room = limit - used
                if rest.length <= room + _EPSILON:  # a piece within the epsilon of the room is trimmed to it, so no part passes the limit
                    keep = rest if rest.length <= room else LimitLength._divide(rest, room)[0]
                    overhang += rest.length - keep.length
                    parts[-1].append(keep)
                    used += keep.length
                    rest = None
                else:
                    head, rest = LimitLength._divide(rest, room)
                    parts[-1].append(head)
                    used = limit
        short_last = len(parts) > 1 and sum(p.length for p in parts[-1]) < max(settings.min_remainder_seconds, _EPSILON)
        if short_last:
            parts.pop()
        dropped = dropped_seconds(total, parts)
        ctx.log(f"Split {total:.1f} s into {len(parts)} part{'s' if len(parts) != 1 else ''} of up to {limit:.0f} s")
        if overhang:
            ctx.log(f"Trimmed {overhang:.3f} s of overhang where parts meet")  # sub-epsilon: more digits than the other lines, or it reads as 0.0 s
        if short_last:
            ctx.log(f"Dropped {dropped:.1f} s, the last part being under the {settings.min_remainder_seconds:.0f} s minimum")
        return PiecesData(items=parts[0], parts=parts)

    @staticmethod
    def _divide(piece: Piece, length: float) -> tuple[Piece, Piece]:
        """The first length seconds of a piece, and the rest of it."""
        cut = piece.start + length
        return piece.model_copy(update={"end": cut}), piece.model_copy(update={"start": cut})

    @staticmethod
    def _drop_shortest(items: list[Piece], limit: float) -> list[Piece]:
        items = list(items)
        while len(items) > 1 and sum(p.length for p in items) > limit + _EPSILON:
            shortest = min(range(len(items)), key=lambda i: (items[i].length, -i))
            del items[shortest]
        return items

    @staticmethod
    def _keep_first(items: list[Piece], limit: float, trim_from: str) -> PiecesData:
        kept: list[Piece] = []
        left = limit
        for piece in items:
            if piece.length <= left + _EPSILON:
                kept.append(piece)
                left -= piece.length
            elif left >= _SLIVER:
                if trim_from == "start":
                    stop = piece.end if piece.end is not None else piece.clip_duration
                    kept.append(piece.model_copy(update={"start": stop - left}))
                else:
                    kept.append(piece.model_copy(update={"end": piece.start + left}))
                break
            else:
                break
        return PiecesData(items=kept)


STAGE = LimitLength()
