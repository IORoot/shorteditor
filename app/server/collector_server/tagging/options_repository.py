from __future__ import annotations

import unicodedata

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database

MAX_TAGS_RANGE = (1, 20)
IMAGE_MAX_EDGE_RANGE = (256, 4096)
DEFAULT_MAX_TAGS = 5
DEFAULT_IMAGE_MAX_EDGE = 1024
DEFAULT_THRESHOLD = 0.6
THRESHOLD_RANGE = (0.0, 1.0)
MAX_MODEL_LENGTH = 200

_MAX_TAGS = "max_tags"
_IMAGE_MAX_EDGE = "image_max_edge"
_MODEL = "model"
_THRESHOLD = "threshold"


class InvalidOption(ValueError):
    """An option value is outside what is allowed. The message is for the user."""


class TaggingOptions(CamelModel):
    max_tags: int = DEFAULT_MAX_TAGS
    image_max_edge: int = DEFAULT_IMAGE_MAX_EDGE
    # A tag whose confidence is at least this (0 to 1) is applied; a lower one goes to the review queue.
    threshold: float = DEFAULT_THRESHOLD
    # The OpenRouter model id chosen for tagging. None means no choice: the model the pipeline uses.
    model: str | None = None


def _checked(label: str, value: int, allowed: tuple[int, int]) -> int:
    low, high = allowed
    if not low <= value <= high:
        raise InvalidOption(f"{label} must be between {low} and {high}")
    return value


def checked_threshold(value: object) -> float:
    """The threshold as a number from 0 to 1. Raises InvalidOption for anything else, including text and true or false."""
    low, high = THRESHOLD_RANGE
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:  # NaN fails the range test
        raise InvalidOption(f"Threshold must be a number between {low:g} and {high:g}")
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
            max_tags=int(stored.get(_MAX_TAGS, defaults.max_tags)),
            image_max_edge=int(stored.get(_IMAGE_MAX_EDGE, defaults.image_max_edge)),
            threshold=float(stored.get(_THRESHOLD, defaults.threshold)),
            model=stored.get(_MODEL),
        )

    def update(self, *, max_tags: int | None = None, image_max_edge: int | None = None, threshold: object = None, model: str | None = None, clear_model: bool = False) -> TaggingOptions:
        """Change the given options and leave the others. An empty model id, or clear_model, removes the choice.
        Raises InvalidOption, changing nothing, when any value is not allowed."""
        changes: dict[str, str] = {}
        if max_tags is not None:
            changes[_MAX_TAGS] = str(_checked("Tags per file", max_tags, MAX_TAGS_RANGE))
        if image_max_edge is not None:
            changes[_IMAGE_MAX_EDGE] = str(_checked("Image longest edge", image_max_edge, IMAGE_MAX_EDGE_RANGE))
        if threshold is not None:
            changes[_THRESHOLD] = repr(checked_threshold(threshold))
        chosen = checked_model(model) if model is not None else None
        if chosen is not None:
            changes[_MODEL] = chosen
        with self._db.transaction() as conn:
            for key, value in changes.items():
                conn.execute("INSERT INTO tagging_options (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
            if clear_model or (model is not None and chosen is None):
                conn.execute("DELETE FROM tagging_options WHERE key = ?", (_MODEL,))
        return self.get()
