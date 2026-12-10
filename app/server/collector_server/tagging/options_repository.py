from __future__ import annotations

import unicodedata

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database

from .proxy_video import DEFAULT_PROXY_QUALITY, PROXY_QUALITIES

MAX_TAGS_RANGE = (1, 20)
IMAGE_MAX_EDGE_RANGE = (256, 4096)
DEFAULT_MAX_TAGS = 5
DEFAULT_IMAGE_MAX_EDGE = 1024
DEFAULT_THRESHOLD = 0.6
THRESHOLD_RANGE = (0.0, 1.0)
MAX_MODEL_LENGTH = 200
VIDEO_FRAME_MODE_SPREAD = "spread"  # a number of frames sampled across the video
VIDEO_FRAME_MODE_SINGLE = "single"  # one frame at a chosen position
VIDEO_FRAME_MODES = (VIDEO_FRAME_MODE_SPREAD, VIDEO_FRAME_MODE_SINGLE)
VIDEO_FRAME_COUNT_RANGE = (2, 16)
DEFAULT_VIDEO_FRAME_COUNT = 6
VIDEO_FRAME_POSITION_RANGE = (0.0, 100.0)  # percent of the way through the video
DEFAULT_VIDEO_FRAME_POSITION = 50.0
VIDEO_INPUT_FRAMES = "frames"  # a video is tagged from frames sampled from it
VIDEO_INPUT_PROXY = "proxy"  # a video is tagged from a low-resolution proxy of the whole of it
VIDEO_INPUTS = (VIDEO_INPUT_FRAMES, VIDEO_INPUT_PROXY)
ENGINE_AI = "ai"  # tags are chosen by a vision model, from the tags offered to it
ENGINE_APPLE = "apple"  # tags are Apple Vision's own labels (macOS only)
ENGINES = (ENGINE_AI, ENGINE_APPLE)
APPLE_PROXY_REFUSAL = "The Apple engine classifies frames. Choose sampled frames for video"
CONCURRENCY_RANGE = (1, 8)
DEFAULT_CONCURRENCY = 2

_ENGINE = "engine"
_MAX_TAGS = "max_tags"
_IMAGE_MAX_EDGE = "image_max_edge"
_MODEL = "model"
_THRESHOLD = "threshold"
_VIDEO_FRAME_MODE = "video_frame_mode"
_VIDEO_FRAME_COUNT = "video_frame_count"
_VIDEO_FRAME_POSITION = "video_frame_position"
_VIDEO_INPUT = "video_input"
_PROXY_QUALITY = "proxy_quality"
_CONCURRENCY = "concurrency"
_AUTO_RESUME = "auto_resume"


class InvalidOption(ValueError):
    """An option value is outside what is allowed. The message is for the user."""


class TaggingOptions(CamelModel):
    # What chooses the tags: "ai" (a vision model; the model and video input options apply) or "apple" (Apple Vision, macOS only; the model and proxy options do not).
    engine: str = ENGINE_AI
    max_tags: int = DEFAULT_MAX_TAGS
    image_max_edge: int = DEFAULT_IMAGE_MAX_EDGE
    # A tag whose confidence is at least this (0 to 1) is applied; a lower one goes to the review queue.
    threshold: float = DEFAULT_THRESHOLD
    # The OpenRouter model id chosen for tagging. None means no choice: the model the pipeline uses.
    model: str | None = None
    # How a video is tagged: "spread" samples video_frame_count frames across it; "single" takes the one frame at video_frame_position.
    video_frame_mode: str = VIDEO_FRAME_MODE_SPREAD
    video_frame_count: int = DEFAULT_VIDEO_FRAME_COUNT
    video_frame_position: float = DEFAULT_VIDEO_FRAME_POSITION  # percent of the way through the video, 0 to 100
    # What a video is sent as: "frames" (the three video_frame_* options apply) or "proxy" (a low-resolution copy of the whole video, made at proxy_quality).
    video_input: str = VIDEO_INPUT_FRAMES
    proxy_quality: str = DEFAULT_PROXY_QUALITY  # a name from PROXY_QUALITIES
    concurrency: int = DEFAULT_CONCURRENCY  # how many files a run tags at the same time, 1 to 8; a change applies to a run that is going
    auto_resume: bool = True  # whether a run that was going when the app stopped goes on by itself at the next start, rather than waiting paused


def _checked(label: str, value: int, allowed: tuple[int, int]) -> int:
    low, high = allowed
    if not low <= value <= high:
        raise InvalidOption(f"{label} must be between {low} and {high}")
    return value


def checked_concurrency(value: object) -> int:
    """How many files a run tags at once: a whole number from 1 to 8. Raises InvalidOption for anything else, including text, decimals, true or false and null."""
    low, high = CONCURRENCY_RANGE
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise InvalidOption(f"At the same time must be between {low} and {high}")
    return value


def checked_threshold(value: object) -> float:
    """The threshold as a number from 0 to 1. Raises InvalidOption for anything else, including text and true or false."""
    low, high = THRESHOLD_RANGE
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:  # NaN fails the range test
        raise InvalidOption(f"Threshold must be a number between {low:g} and {high:g}")
    return float(value)


def checked_auto_resume(value: object) -> bool:
    """Whether to resume automatically. Raises InvalidOption for anything but true or false."""
    if not isinstance(value, bool):
        raise InvalidOption("Resume interrupted runs automatically must be on or off")
    return value


def checked_engine(value: object) -> str:
    """The engine: ai or apple. Raises InvalidOption for anything else, including a value that is not text."""
    if not isinstance(value, str) or value not in ENGINES:
        raise InvalidOption(f"Engine must be one of: {', '.join(ENGINES)}")
    return value


def check_engine_takes_video_input(engine: str, video_input: str) -> None:
    """Raises InvalidOption when this engine and video input go together badly: Apple Vision classifies frames, never a proxy."""
    if engine == ENGINE_APPLE and video_input == VIDEO_INPUT_PROXY:
        raise InvalidOption(APPLE_PROXY_REFUSAL)


def checked_video_frame_mode(value: object) -> str:
    """The frame mode: spread or single. Raises InvalidOption for anything else."""
    if not isinstance(value, str) or value not in VIDEO_FRAME_MODES:
        raise InvalidOption(f"Video frames must be one of: {', '.join(VIDEO_FRAME_MODES)}")
    return value


def checked_video_input(value: object) -> str:
    """The video input: frames or proxy. Raises InvalidOption for anything else, including a value that is not text."""
    if not isinstance(value, str) or value not in VIDEO_INPUTS:
        raise InvalidOption(f"Video input must be one of: {', '.join(VIDEO_INPUTS)}")
    return value


def checked_proxy_quality(value: object) -> str:
    """The proxy quality: low, medium or high. Raises InvalidOption for anything else, including a value that is not text."""
    if not isinstance(value, str) or value not in PROXY_QUALITIES:
        raise InvalidOption(f"Proxy quality must be one of: {', '.join(PROXY_QUALITIES)}")
    return value


def checked_video_frame_position(value: object) -> float:
    """The position as a number from 0 to 100. Raises InvalidOption for anything else, including text and true or false."""
    low, high = VIDEO_FRAME_POSITION_RANGE
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:  # NaN fails the range test
        raise InvalidOption(f"Frame position must be a number between {low:g} and {high:g}")
    return float(value)


# Control, format (zero-width and the like) and every kind of separator: none belongs in a model id.
INVISIBLE_CATEGORIES = {"Cc", "Cf", "Zs", "Zl", "Zp"}


def checked_model(raw: str) -> str | None:
    """The model id trimmed, or None when it is empty (no choice). Raises InvalidOption for an id with spaces or invisible characters or one that is too long."""
    model = raw.strip()
    if any(char.isspace() or unicodedata.category(char) in INVISIBLE_CATEGORIES for char in model):
        raise InvalidOption("Model must not contain spaces")
    if len(model) > MAX_MODEL_LENGTH:
        raise InvalidOption(f"Model must be at most {MAX_MODEL_LENGTH} characters")
    return model or None


class TaggingOptionsRepository:
    """The Tagging tab's settings, kept as key and value rows in the app's database. A key with no row has its default."""

    def __init__(self, db: Database) -> None:
        self._db = db
        db.execute("CREATE TABLE IF NOT EXISTS tagging_options (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def get(self) -> TaggingOptions:
        stored = {row["key"]: row["value"] for row in self._db.query("SELECT key, value FROM tagging_options")}
        defaults = TaggingOptions()
        return TaggingOptions(
            engine=stored.get(_ENGINE, defaults.engine),
            max_tags=int(stored.get(_MAX_TAGS, defaults.max_tags)),
            image_max_edge=int(stored.get(_IMAGE_MAX_EDGE, defaults.image_max_edge)),
            threshold=float(stored.get(_THRESHOLD, defaults.threshold)),
            model=stored.get(_MODEL),
            video_frame_mode=stored.get(_VIDEO_FRAME_MODE, defaults.video_frame_mode),
            video_frame_count=int(stored.get(_VIDEO_FRAME_COUNT, defaults.video_frame_count)),
            video_frame_position=float(stored.get(_VIDEO_FRAME_POSITION, defaults.video_frame_position)),
            video_input=stored.get(_VIDEO_INPUT, defaults.video_input),
            proxy_quality=stored.get(_PROXY_QUALITY, defaults.proxy_quality),
            concurrency=int(stored.get(_CONCURRENCY, defaults.concurrency)),
            auto_resume=stored.get(_AUTO_RESUME, "1" if defaults.auto_resume else "0") == "1",
        )

    def update(
        self, *, max_tags: int | None = None, image_max_edge: int | None = None, threshold: object = None, model: str | None = None, clear_model: bool = False,
        video_frame_mode: object = None, video_frame_count: int | None = None, video_frame_position: object = None,
        video_input: object = None, proxy_quality: object = None,
        concurrency: object = None, auto_resume: object = None, engine: object = None,
    ) -> TaggingOptions:
        """Change the given options and leave the others. An empty model id, or clear_model, removes the choice.
        Raises InvalidOption, changing nothing, when any value is not allowed."""
        changes: dict[str, str] = {}
        if engine is not None:
            changes[_ENGINE] = checked_engine(engine)
        if max_tags is not None:
            changes[_MAX_TAGS] = str(_checked("Tags per file", max_tags, MAX_TAGS_RANGE))
        if image_max_edge is not None:
            changes[_IMAGE_MAX_EDGE] = str(_checked("Image longest edge", image_max_edge, IMAGE_MAX_EDGE_RANGE))
        if threshold is not None:
            changes[_THRESHOLD] = repr(checked_threshold(threshold))
        if video_frame_mode is not None:
            changes[_VIDEO_FRAME_MODE] = checked_video_frame_mode(video_frame_mode)
        if video_frame_count is not None:
            changes[_VIDEO_FRAME_COUNT] = str(_checked("Frames per video", video_frame_count, VIDEO_FRAME_COUNT_RANGE))
        if video_frame_position is not None:
            changes[_VIDEO_FRAME_POSITION] = repr(checked_video_frame_position(video_frame_position))
        if video_input is not None:
            changes[_VIDEO_INPUT] = checked_video_input(video_input)
        if proxy_quality is not None:
            changes[_PROXY_QUALITY] = checked_proxy_quality(proxy_quality)
        if concurrency is not None:
            changes[_CONCURRENCY] = str(checked_concurrency(concurrency))
        if auto_resume is not None:
            changes[_AUTO_RESUME] = "1" if checked_auto_resume(auto_resume) else "0"
        chosen = checked_model(model) if model is not None else None
        if chosen is not None:
            changes[_MODEL] = chosen
        with self._db.transaction() as conn:
            for key, value in changes.items():
                conn.execute("INSERT INTO tagging_options (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
            if clear_model or (model is not None and chosen is None):
                conn.execute("DELETE FROM tagging_options WHERE key = ?", (_MODEL,))
        return self.get()
