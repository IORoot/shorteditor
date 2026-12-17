from __future__ import annotations

import base64
import fnmatch
import os
import re
import tempfile
import time
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from collector_server.shared import openrouter
from collector_server.shared.camel_model import CamelModel
from collector_server.shared.ffmpeg import FfmpegRunner
from collector_server.shared.worker import LocalWorker
from collector_server.shared.worker_files import LOCAL_FILES, Files

from ..ai_detect_log import read_sections
from ..ai_proxy import CRF_RANGE, FPS_RANGE, HEIGHTS, ProxyHeight, ProxySettings, ai_proxy_file
from ..detect_chunks import DEFAULT_CHUNK_SECONDS, DEFAULT_OVERLAP_SECONDS, check_chunking, merge_intervals, plan_chunks, shift_chunk_intervals
from ..pieces import Piece, PiecesData
from ..stage_api import StageContext, StageError
from . import cut_versions as versions

MAX_ANSWER_RETRIES = 2  # shortcut: each clip is asked again at most this many times; raise if answers are often fixed by a second ask
MAX_VIDEO_RETRIES = 3  # shortcut: a chunk the model rejects as video is retried at most this many times, each at a lower height; raise if long clips still fail
VIDEO_RETRY_LESS_SECONDS = 20.0  # shortcut: each retry cuts the chunk this many seconds shorter
TIME_SLACK = 0.5  # seconds past the clip's edges that a timestamp may run before it counts as wrong
BUILT_IN = ("SOURCE_NAME", "DURATION_SECONDS", "MAX_CUT_CONTEXT_SECONDS", "MEDIA_NOTE")  # filled in for every clip; MEDIA_NOTE says how the model is sent the clip
RESERVED = (*BUILT_IN, "PROBLEMS")  # PROBLEMS is only filled in for the invalid timestamp prompt
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,39}")
_PLACEHOLDER = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")

DEFAULT_RETRY = "Your answer could not be read. Answer again with only the JSON in the format from the instructions, and no other text."
DEFAULT_NO_SECTIONS = "Your answer had no sections. Look at the whole clip again and answer with every action you can see, in the JSON format from the instructions, and no other text."
DEFAULT_OUTPUT_LIMIT = "Your answer was cut off because it was too long. Answer again with fewer intervals, joining neighbouring ones, and only the JSON in the format from the instructions."
DEFAULT_INVALID = "These timestamps were invalid: {{PROBLEMS}}. Answer again with every interval inside 0 and {{DURATION_SECONDS}} seconds, with end after start, and only the JSON in the format from the instructions."
DEFAULT_VARIABLES = {"MAX_MODEL_SECTION_SECONDS": "30", "MAX_CLASS_CUT_SECONDS": "60"}


SendMode = Literal["frames", "proxy"]


class DetectSettings(CamelModel):
    prompt: str = Field(
        """Find usable action clips in the full parkour practice video {{SOURCE_NAME}}, duration {{DURATION_SECONDS}} seconds. Detect individual attempts and repetitions: approaches into skills, jumps, vaults, climbs, swings, flips, wall runs, balance, drops, catches, transitions, and landings. The goal is to trim boring gaps, not to keep only highlight instants. Preserve each distinct practice attempt as its own interval, including its connected approach, obstacle interaction, landing, and immediate recovery/repositioning. A cautious climb, controlled traverse, incomplete attempt, or ordinary-looking movement on an obstacle still counts as parkour practice. Exclude only clearly unrelated talking, prolonged waiting, and walking between attempts. Inspect the entire timeline and segment at each real restart: a new approach, reset, separate obstacle attempt, or resumed movement after a pause starts a new clip. Do not merge several distinct attempts into one long interval; do not split one continuous attempt into tiny action labels. If the video visibly contains multiple distinct attempts, return at least two separate intervals. Prefer preserving a complete attempt over tight highlight-only boundaries. Never omit visible practice just because a precise boundary is uncertain; estimate the nearest reasonable visible source times. Do not invent off-screen actions or timestamps. Return intervals in chronological order, separated only where there is an obvious boring gap or a distinct new attempt. Keep continuous useful movement together. Use seconds from the start of the video you are given, where 0 is its first frame, not proxy time, frames, percentages, or fractions; the supplied proxy has the same duration and playback speed as the source. Check timestamps against the complete timeline and each attempt. Each model interval must be at most {{MAX_MODEL_SECTION_SECONDS}} seconds because the editor adds up to {{MAX_CUT_CONTEXT_SECONDS}} seconds on each side; Prefer keeping each final edited cut at or below {{MAX_CLASS_CUT_SECONDS}} seconds. If connected attempts merge into a longer cut after buffering, warn with the final duration and continue without blocking or truncating it. Split a longer continuous attempt only at a natural pause/reset when visible. Use minimum 0.5-second intervals, maximum 30 intervals, non-overlapping, descriptive concise action labels. JSON only: {"sections":[{"start":1.0,"end":5.0,"action":"climb attempt"},{"start":8.0,"end":12.0,"action":"vault attempt"}]} Select at least two distinct separated clips from this source when two practice attempts are visible; split at the visible reset or new approach. Do not satisfy the clip count by splitting continuous motion arbitrarily. Segment by attempt, not by named skill: keep a single try's linked movements together, but split whenever the participant resets or begins a separate repetition.""",
        min_length=1,
        max_length=4000,
        title="Prompt",
        description="What to look for, and the answer format the stage can read. Use {{NAME}} for a variable: the built-in SOURCE_NAME, DURATION_SECONDS and MAX_CUT_CONTEXT_SECONDS, or one of your own below.",
    )
    variables: dict[str, str] = Field(
        default=DEFAULT_VARIABLES,
        max_length=30,
        title="Variables",
        description="Your own values for {{NAME}} in the prompts, such as MAX_CLASS_CUT_SECONDS = 60. Names are letters, digits and underscores.",
    )
    retry_prompt: str = Field(DEFAULT_RETRY, min_length=1, max_length=4000, title="Retry prompt", description="Sent when the answer cannot be read, so the model answers again.")
    no_sections_retry_prompt: str = Field(DEFAULT_NO_SECTIONS, min_length=1, max_length=4000, title="No sections retry prompt", description="Sent when the answer has an empty list of sections, so the model looks again.")
    output_limit_retry_prompt: str = Field(DEFAULT_OUTPUT_LIMIT, min_length=1, max_length=4000, title="Output-limit retry prompt", description="Sent when the model's answer is cut off by its length limit.")
    invalid_timestamp_prompt: str = Field(DEFAULT_INVALID, min_length=1, max_length=4000, title="Invalid timestamp prompt", description="Sent when intervals have bad times. {{PROBLEMS}} lists the bad ones.")
    frames_per_second: float = Field(1.0, ge=0.1, le=2.0, title="Frames per second", description="How many frames a second are sent to the model.")
    padding_before: float = Field(0.25, ge=0, le=10, title="Padding before (seconds)", description="Extra time kept before each action.")
    padding_after: float = Field(0.25, ge=0, le=10, title="Padding after (seconds)", description="Extra time kept after each action.")
    merge_gap: float = Field(1.0, ge=0, le=30, title="Join actions closer than (seconds)", description="Actions this close together become one part.")
    min_action: float = Field(0.5, ge=0, le=30, title="Drop actions shorter than (seconds)", description="Very short parts are left out.")
    cut_points: Literal["use_stored", "always_send"] = Field(
        "use_stored", title="Cut points",
        description="Use the stored cut points of a clip when it has some, or send every clip to the model again and store the answer as a new version."
    )
    use_stored_once: bool = Field(False, json_schema_extra={"hidden": True})  # set from the card for one run: choosing a version must not call the model, whatever Cut points says
    resend: list[str] = Field([], max_length=500, json_schema_extra={"hidden": True})  # set from the card: clips to send again once, or "*" for all of them
    send_mode: SendMode = Field("frames", title="Send", description="Frames: still frames sampled from the clip at Frames per second. Proxy: a low-resolution copy of the clip, sent as video.")
    proxy_height: ProxyHeight = Field(720, title="Proxy height", description="Height in pixels of the proxy video. Used in proxy mode.")
    proxy_crf: int = Field(32, ge=CRF_RANGE[0], le=CRF_RANGE[1], title="Proxy CRF", description="Quality of the proxy video: lower is better and bigger. Used in proxy mode.")
    proxy_fps: float = Field(2.0, ge=FPS_RANGE[0], le=FPS_RANGE[1], title="Proxy frame rate", description="Frames a second in the proxy video. Used in proxy mode.")
    chunk_seconds: float = Field(DEFAULT_CHUNK_SECONDS, gt=0, title="Chunk length (seconds)", description="Longest part of a clip sent in one model call. At most 120 seconds.")
    chunk_overlap: float = Field(DEFAULT_OVERLAP_SECONDS, ge=0, le=60, title="Chunk overlap (seconds)", description="How far neighbouring chunks overlap, so an action on a boundary is seen whole.")

    @model_validator(mode="before")
    @classmethod
    def _old_reuse_setting(cls, values: Any) -> Any:
        """A pipeline saved before versions had a Reuse saved results checkbox."""
        if isinstance(values, dict) and "reuseResults" in values or isinstance(values, dict) and "reuse_results" in values:
            values = dict(values)
            reuse = values.pop("reuseResults", values.pop("reuse_results", True))
            values.setdefault("cutPoints", "use_stored" if reuse else "always_send")
        return values

    @property
    def proxy_mode(self) -> bool:
        return self.send_mode == "proxy"

    @model_validator(mode="after")
    def _chunking_is_allowed(self) -> DetectSettings:
        check_chunking(self.chunk_seconds, self.chunk_overlap)
        return self

    @field_validator("variables")
    @classmethod
    def _names_are_usable(cls, value: dict[str, str]) -> dict[str, str]:
        for name, text in value.items():
            if not _NAME.fullmatch(name):
                raise ValueError(f"{name} is not a usable name. Use letters, digits and underscores, starting with a letter")
            if name in RESERVED:
                raise ValueError(f"{name} is built in. Pick another name")
            if len(text) > 500:
                raise ValueError(f"The value of {name} is longer than 500 characters")
        return value


class ClipRefused(Exception):
    """OpenRouter would not look at this clip's frames, so the clip is skipped rather than failing the batch."""


class VideoRefused(Exception):
    """OpenRouter rejected a video chunk for its length, size or resolution, so a shorter or lower one may be accepted."""


class ModelCall:
    """What the model calls of one clip share: the stage context, the settings and the OpenRouter key."""

    def __init__(self, ctx: StageContext, settings: DetectSettings, key: str) -> None:
        self.ctx, self.settings, self.key = ctx, settings, key


class PieceCalls:
    """The model calls for one piece. Each chunk is one call, in frames or as proxy video. A video chunk the model rejects is
    cut shorter and sent at the next lower height. The chunks' intervals are shifted to clip seconds and merged over the whole piece,
    so cut points are never worked out per chunk. Every call is added to ctx.ai_calls, the records the AI detect log reads."""

    def __init__(self, piece: Piece, number: int, settings: DetectSettings, ctx: StageContext, key: str) -> None:
        self.piece, self.number, self.settings, self.ctx = piece, number, settings, ctx
        self.call = ModelCall(ctx, settings, key)
        self.name = os.path.basename(piece.clip)
        self.proxies: dict[int, str] = {}  # this piece's proxy file per height: encoded once each
        self.calls_made = 0  # numbers each chunk's frame folder, so folders are not reused

    def run(self) -> list[tuple[float, float]]:
        found: list[tuple[float, float]] = []
        for start, end in plan_chunks(self.piece.length, self.settings.chunk_seconds, self.settings.chunk_overlap):
            found += self.chunk(start, end, self.settings.proxy_height, depth=0)
        return merge_intervals(found)

    def chunk(self, start: float, end: float, height: int, depth: int) -> list[tuple[float, float]]:
        """The intervals of one chunk in clip seconds. A rejected video is retried at the next lower height, cut shorter, at most MAX_VIDEO_RETRIES times."""
        try:
            return self.ask_chunk(start, end, height, depth)
        except VideoRefused as error:
            if not self.settings.proxy_mode:
                raise StageError(str(error)) from error
            if depth == MAX_VIDEO_RETRIES:
                raise StageError(f"{error}. It was retried {depth} times at lower heights and shorter chunks") from error
            lower, shorter = lower_height(height), (end - start) - VIDEO_RETRY_LESS_SECONDS
            if shorter <= self.settings.chunk_overlap:
                raise StageError(f"{error}. The chunk is too short to cut shorter") from error
            self.ctx.log(f"{self.name}: the model rejected a {end - start:g} s chunk at {height} p; retry {depth + 1} of {MAX_VIDEO_RETRIES} at {lower} p with {shorter:g} s chunks")
            found: list[tuple[float, float]] = []
            for part_start, part_end in plan_chunks(end - start, shorter, self.settings.chunk_overlap):
                found += self.chunk(start + part_start, start + part_end, lower, depth + 1)
            return found

    def ask_chunk(self, start: float, end: float, height: int, depth: int) -> list[tuple[float, float]]:
        """One model call for a chunk, then its intervals in clip seconds. The prompt is made for this chunk alone."""
        settings, ctx, piece = self.settings, self.ctx, self.piece
        length = end - start
        self.calls_made += 1
        values = clip_values(settings, self.name, length)  # the model sees only this chunk, so its length and times are the chunk's
        prompt = render(settings.prompt, values)
        source_start, source_end = piece.start + start, piece.start + end
        if settings.proxy_mode:
            proxy = self.proxy(height)
            with tempfile.TemporaryDirectory() as folder:
                target = os.path.join(folder, "chunk.mp4")
                cut_chunk(proxy, source_start, length, target)
                with open(target, "rb") as file:
                    video = file.read()
            content = first_video_content(prompt, video)
            shown = shown_content(content, f"the proxy video of {source_start:g} s to {source_end:g} s, {height} p, CRF {settings.proxy_crf}, {settings.proxy_fps} frames per second, {len(video)} bytes")
            detail = {"frames": None, "proxy": {"height": height, "crf": settings.proxy_crf, "fps": settings.proxy_fps}}
            what = f"a {length:g} s video chunk at {height} p"
        else:
            frames_dir = os.path.join(ctx.work_dir, f"frames-{self.number}-{self.calls_made}")
            ctx.files.makedirs(frames_dir)
            frames = extract_frames(ctx, piece.model_copy(update={"start": source_start, "end": source_end}), frames_dir, settings.frames_per_second)
            content = first_content(prompt, frames, length, ctx.files)
            shown = shown_content(content, "")
            detail = {"frames": len(frames), "proxy": None}
            what = f"{len(frames)} frames of {start:g} to {end:g} s"
        answers: list[dict] = []
        record = {"model": ctx.ai_model, "mode": settings.send_mode, "chunk_start": source_start, "chunk_end": source_end, "overlap": settings.chunk_overlap,
                  "attempt": depth, **detail, "answers": answers, "error": None, "intervals": []}
        ctx.ai_calls.append(record)
        ctx.log(f"Sending {what} of {self.name} to {ctx.ai_model}")
        try:
            raw = ask_until_usable(self.call, values, content, length, answers, shown)
        except ClipRefused:
            record["error"] = f"OpenRouter refused the {sent_what(settings)} (content safety screening)"
            raise
        except (VideoRefused, StageError) as error:
            record["error"] = str(error)
            raise
        shifted = shift_chunk_intervals(raw, start, end, piece.length)
        record["intervals"] = [[a, b] for a, b in shifted]
        return shifted

    def proxy(self, height: int) -> str:
        """The kept proxy of this piece's clip at this height. It is encoded once per height, and read from the cache after that."""
        if height not in self.proxies:
            ai = self.ctx.ai_proxies
            if ai is None:
                raise StageError("The AI proxy cache is not set up, so proxy mode cannot run")
            try:
                fingerprint = f"{self.ctx.files.size(self.piece.clip)}|{self.ctx.files.mtime(self.piece.clip)}"
            except OSError as error:
                raise StageError(f"Cannot read {self.name} to make its proxy") from error
            self.proxies[height] = ai_proxy_file(ai.cache, worker=ai.worker, batch_id=ai.batch_id, source=self.piece.clip, fingerprint=fingerprint,
                                                 settings=ProxySettings(height=height, crf=self.settings.proxy_crf, fps=self.settings.proxy_fps))
        return self.proxies[height]


class DetectAction:
    key = "detect_action"
    title = "Detect action"
    description = "Asks an AI model for the start and end of every action in each clip, and keeps only those parts."
    settings_model = DetectSettings
    transitions = {"pieces": "pieces"}
    position = "any"

    def run(self, data: PiecesData, settings: DetectSettings, ctx: StageContext) -> PiecesData:
        key = (ctx.ai_key or "").strip()
        if not key:
            raise StageError("Add your OpenRouter key in Settings to use Detect action")
        check_variables(settings)
        if settings.proxy_mode:
            check_video_input(ctx, key)  # before any clip is encoded
        found: list[Piece] = []
        report: list[dict] = []
        for number, piece in enumerate(data.items):
            name = os.path.basename(piece.clip)
            raw, used = self._saved_or_asked(piece, number, settings, ctx, key)
            parts = tidy_parts(raw, piece.length, settings.padding_before, settings.padding_after, settings.merge_gap, settings.min_action)
            if used:
                report.append(describe_versions(piece, used, settings, ctx))
            for start, end in parts:
                found.append(piece.model_copy(update={"start": piece.start + start, "end": piece.start + end}))
            ctx.log(f"{name}: {len(parts)} action parts")
        if not found:
            raise StageError("The AI found no action in these clips")
        ctx.log(f"Found {len(found)} action parts")
        ctx.stage_report["clips"] = report
        return PiecesData(items=found)

    @staticmethod
    def _saved_or_asked(piece: Piece, number: int, settings: DetectSettings, ctx: StageContext, key: str) -> tuple[list[tuple[float, float]], dict]:
        """The model's raw parts for this piece: the version this card uses, or a new version made by asking the model.
        Also what to show about the versions, or an empty dict when nothing is stored."""
        root = ctx.cache_root
        name = os.path.basename(piece.clip)
        clip = clip_key(piece, ctx.files, ctx.cache_scope) if root else None  # a clip that cannot be read has no key: it is sent and nothing is stored
        again = "*" in settings.resend or (clip is not None and clip in settings.resend)
        if root and clip and (settings.cut_points == "use_stored" or settings.use_stored_once) and not again:
            stored = versions.list_versions(root, clip)
            if stored:
                chosen = versions.selected(root, clip, ctx.card_id) or stored[-1]["number"]
                versions.select(root, clip, ctx.card_id, chosen)
                ctx.log(f"Used stored cut points for {name}: version {chosen}")
                return next(v for v in versions.list_versions(root, clip) if v["number"] == chosen)["ranges"], {"status": "stored", "version": chosen}
        try:
            raw = PieceCalls(piece, number, settings, ctx, key).run()
        except ClipRefused:
            # not stored, so the next run asks again
            ctx.log(f"Skipped {name}: OpenRouter refused its {sent_what(settings)} (content safety screening)")
            return [], {}
        if root and clip:
            made = versions.add(root, clip, ctx.ai_model, settings.prompt, raw)
            versions.select(root, clip, ctx.card_id, made)
            ctx.log(f"Stored the new cut points of {name} as version {made}")
            return [(float(a), float(b)) for a, b in raw], {"status": "new", "version": made}
        return raw, {}


def describe_versions(piece: Piece, used: dict, settings: DetectSettings, ctx: StageContext) -> dict:
    """What the card view shows for a clip piece: the version in use and every version, with the cuts each would make now."""
    stored = versions.list_versions(ctx.cache_root, clip_key(piece, ctx.files, ctx.cache_scope))
    rows = []
    for version in stored:
        cuts = tidy_parts([(a, b) for a, b in version["ranges"]], piece.length, settings.padding_before, settings.padding_after, settings.merge_gap, settings.min_action)
        rows.append({"number": version["number"], "createdAt": version["created_at"], "model": version["model"], "prompt": version["prompt"],
                     "cuts": [[a, b] for a, b in cuts], "cutCount": len(cuts), "keptSeconds": round(sum(b - a for a, b in cuts), 3)})
    return {"clipKey": clip_key(piece, ctx.files, ctx.cache_scope), "name": os.path.basename(piece.clip), "start": piece.start, "end": piece.end if piece.end is not None else piece.clip_duration,
            "status": used["status"], "version": used["version"], "versions": rows}


def clip_key(piece: Piece, files: Files = LOCAL_FILES, worker: str = "") -> str | None:
    """The name of a clip piece in the version store, or None for a clip that cannot be read. `files` is the disk the clip is on
    and `worker` that disk's worker id ("" for this computer): the size and time of a worker's file are read there."""
    try:
        size, mtime = files.size(piece.clip), files.mtime(piece.clip)
    except OSError:
        return None
    return versions.key_for(piece.clip, size, mtime, piece.start, piece.end or piece.clip_duration, worker)


def sent_what(settings: DetectSettings) -> str:
    """What the model is sent for a chunk, for messages: the frames, or the video."""
    return "video" if settings.proxy_mode else "frames"


def check_variables(settings: DetectSettings) -> None:
    """Refuses a prompt that names a variable nobody defined, before any clip is sent."""
    known = set(BUILT_IN) | set(settings.variables)
    for label, text, extra in (
        ("prompt", settings.prompt, set()),
        ("retry prompt", settings.retry_prompt, set()),
        ("no sections retry prompt", settings.no_sections_retry_prompt, set()),
        ("output-limit retry prompt", settings.output_limit_retry_prompt, set()),
        ("invalid timestamp prompt", settings.invalid_timestamp_prompt, {"PROBLEMS"}),
    ):
        unknown = sorted(set(_PLACEHOLDER.findall(text)) - known - extra)
        if unknown:
            names = ", ".join("{{" + name + "}}" for name in unknown)
            raise StageError(f"The {label} uses {names}, which is not a variable. Define it under Variables, or use a built-in name")


def clip_values(settings: DetectSettings, name: str, duration: float) -> dict[str, str]:
    """What each {{NAME}} stands for in this clip: the built-ins, then the user's own variables."""
    return {
        "SOURCE_NAME": name,
        "DURATION_SECONDS": f"{duration:.1f}",
        "MAX_CUT_CONTEXT_SECONDS": f"{max(settings.padding_before, settings.padding_after):g}",
        "MEDIA_NOTE": media_note(settings),
        **settings.variables,
    }


def media_note(settings: DetectSettings) -> str:
    """How the model is sent the clip, for the sentence in the prompt that says what the timing of the media is."""
    if settings.proxy_mode:
        return "the video is a lower-quality copy with the same duration and playback speed as the source"
    return f"the frames are sampled from the source at {settings.frames_per_second:g} per second"


def check_video_input(ctx: StageContext, key: str) -> None:
    """Refuses proxy mode when OpenRouter reports that the model takes no video. Says nothing when OpenRouter reports no input types."""
    types = [str(item).lower() for item in openrouter.check_connection(key, ctx.ai_model).input_types]
    if types and "video" not in types:
        raise StageError(f"The model {ctx.ai_model} does not take video (it takes {', '.join(types)}), so proxy mode cannot send it. Choose frames, or a model that takes video")


def lower_height(height: int) -> int:
    """The next lower proxy height, or the same one when it is already the lowest."""
    lower = [item for item in HEIGHTS if item < height]
    return max(lower) if lower else height


def render(template: str, values: dict[str, str]) -> str:
    """The template with each {{NAME}} replaced by its value."""
    return _PLACEHOLDER.sub(lambda match: values[match.group(1)], template)


def first_video_content(prompt: str, video: bytes) -> list[dict[str, Any]]:
    """The first message in proxy mode: the prompt, then the chunk's video as a data URL."""
    encoded = base64.b64encode(video).decode("ascii")
    return [{"type": "text", "text": prompt}, {"type": "video_url", "video_url": {"url": f"data:video/mp4;base64,{encoded}"}}]


def first_content(prompt: str, frames: list[str], length: float, files: Files = LOCAL_FILES) -> list[dict[str, Any]]:
    """The first message: the prompt, then each frame with its time so the answer can use seconds."""
    step = length / max(1, len(frames))
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for index, path in enumerate(frames):
        encoded = base64.b64encode(files.read_bytes(path)).decode("ascii")
        content.append({"type": "text", "text": f"Frame at {index * step:.1f} s"})
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}})
    return content


def shown_content(content: list[dict[str, Any]], video: str) -> list[dict[str, Any]]:
    """The first message as the AI detect log shows it: the same text in the same order, with each frame and the video described
    instead of written out, so no base64 data is kept. `video` describes the video part; a frame says its number and the frame count."""
    frames = sum(1 for part in content if part["type"] == "image_url")
    shown: list[dict[str, Any]] = []
    frame = 0
    for part in content:
        if part["type"] == "image_url":
            frame += 1
            shown.append({"type": "image", "description": f"frame {frame} of {frames}"})
        elif part["type"] == "video_url":
            shown.append({"type": "video", "description": video})
        else:
            shown.append(part)
    return shown


def ask_until_usable(call: ModelCall, values: dict[str, str], first: list[dict[str, Any]], length: float, answers: list[dict], shown: list[dict[str, Any]] | None = None) -> list[tuple[float, float]]:
    """Asks the model, then asks again in the same conversation while its answer is cut off, unreadable or has bad times.
    Each answer's text, why it stopped and the request as sent (with media described, see shown_content) is added to answers.
    A send that fails is added with no text, so its request is still logged."""
    ctx, settings, key = call.ctx, call.settings, call.key
    shown = first if shown is None else shown
    messages: list[dict[str, Any]] = [{"role": "user", "content": first}]
    retries = 0
    while True:
        sent_at = time.monotonic()
        request = [{"role": "user", "content": shown}, *messages[1:]]
        try:
            text, finish = send(ctx.ai_model, messages, key)
        except (ClipRefused, VideoRefused, StageError) as error:
            answers.append({"text": None, "finish": None, "request": request, "error": str(error)})
            raise
        answers.append({"text": text, "finish": finish, "request": request})
        ctx.log(f"Answer from {ctx.ai_model} after {time.monotonic() - sent_at:.0f} s: {len(text)} characters, stopped because {finish}")
        messages.append({"role": "assistant", "content": text})
        parts: list[tuple[float, float]] = []
        if finish == "length":
            reason, follow = "the answer was cut off", render(settings.output_limit_retry_prompt, values)
        else:
            items = read_sections(text)
            if items is None:
                reason, follow = "the answer could not be read", render(settings.retry_prompt, values)
            elif not items:
                reason, follow = "the answer had no sections", render(settings.no_sections_retry_prompt, values)
            else:
                parts, problems = check_sections(items, length)
                if not problems:
                    return parts
                reason = "some timestamps were invalid"
                follow = render(settings.invalid_timestamp_prompt, {**values, "PROBLEMS": "; ".join(problems)})
        if retries == MAX_ANSWER_RETRIES:
            ctx.log(f"Stopped asking again ({reason}); keeping the usable intervals")
            return parts
        retries += 1
        ctx.log(f"Asking again, {retries} of {MAX_ANSWER_RETRIES} ({reason})")
        messages.append({"role": "user", "content": follow})


def send(model: str, messages: list[dict[str, Any]], key: str) -> tuple[str, str]:
    """The model's answer text and why it stopped ("length" when it ran out of room)."""
    try:
        return openrouter.send(model, messages, key)
    except openrouter.OpenRouterRefused as error:
        raise ClipRefused() from error
    except openrouter.OpenRouterVideoRejected as error:
        raise VideoRefused(str(error)) from error
    except openrouter.OpenRouterError as error:
        raise StageError(str(error)) from error


def check_sections(items: list[Any], length: float) -> tuple[list[tuple[float, float]], list[str]]:
    """The usable intervals inside the clip, and a description of each bad one."""
    parts: list[tuple[float, float]] = []
    problems: list[str] = []
    for item in items:
        try:
            start, end = float(item["start"]), float(item["end"])
        except (KeyError, TypeError, ValueError):
            problems.append(f"{str(item)[:60]} has no usable start and end")
            continue
        if end <= start:
            problems.append(f"{start:g} to {end:g} ends before it starts")
        elif end <= -TIME_SLACK or start >= length + TIME_SLACK:
            problems.append(f"{start:g} to {end:g} is outside the clip")
        else:
            parts.append((max(0.0, start), min(length, end)))
    return parts, problems


def tidy_parts(parts: list[tuple[float, float]], length: float, padding_before: float, padding_after: float, merge_gap: float, min_action: float) -> list[tuple[float, float]]:
    """Pad each part, join parts that are close, and drop the short ones. Never goes outside [0, length]."""
    inside = [(max(0.0, start), min(length, end)) for start, end in parts]  # a saved result may be out of range
    padded = sorted((max(0.0, start - padding_before), min(length, end + padding_after)) for start, end in inside if end > start)
    merged: list[tuple[float, float]] = []
    for start, end in padded:
        if merged and start - merged[-1][1] <= merge_gap:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return [(start, end) for start, end in merged if end - start >= max(min_action, 0.001)]


def cut_chunk(proxy: str, start: float, length: float, target: str) -> None:
    """Cuts a chunk out of the proxy by time. It is re-encoded so the cut is exact, not moved to a key frame. The proxy is kept on this computer."""
    FfmpegRunner(LocalWorker(), lambda line: None).run(["-i", f"file:{proxy}", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-an",
                                                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", target])


def extract_frames(ctx: StageContext, piece: Piece, frames_dir: str, fps: float) -> list[str]:
    """Small frames at the given rate, read from the clip part the piece covers."""
    pattern = os.path.join(frames_dir, "frame-%04d.jpg")
    ctx.ffmpeg.run(["-ss", str(piece.start), "-t", str(piece.length), "-i", f"file:{piece.clip}", "-vf", f"fps={fps},scale=-2:360", "-q:v", "6", pattern])
    return [os.path.join(frames_dir, name) for name in ctx.files.listdir(frames_dir) if fnmatch.fnmatch(name, "frame-*.jpg")]


STAGE = DetectAction()
