from __future__ import annotations

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.database import Database

MAX_TAGS_RANGE = (1, 20)
IMAGE_MAX_EDGE_RANGE = (256, 4096)
DEFAULT_MAX_TAGS = 5
DEFAULT_IMAGE_MAX_EDGE = 1024

_MAX_TAGS = "max_tags"
_IMAGE_MAX_EDGE = "image_max_edge"


class InvalidOption(ValueError):
    """An option value is outside what is allowed. The message is for the user."""


class TaggingOptions(CamelModel):
    max_tags: int = DEFAULT_MAX_TAGS
    image_max_edge: int = DEFAULT_IMAGE_MAX_EDGE


def _checked(label: str, value: int, allowed: tuple[int, int]) -> int:
    low, high = allowed
    if not low <= value <= high:
        raise InvalidOption(f"{label} must be between {low} and {high}")
    return value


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
        )

    def update(self, *, max_tags: int | None = None, image_max_edge: int | None = None) -> TaggingOptions:
        """Change the given options and leave the others. Raises InvalidOption, changing nothing, when any value is out of range."""
        changes: dict[str, int] = {}
        if max_tags is not None:
            changes[_MAX_TAGS] = _checked("Tags per file", max_tags, MAX_TAGS_RANGE)
        if image_max_edge is not None:
            changes[_IMAGE_MAX_EDGE] = _checked("Image longest edge", image_max_edge, IMAGE_MAX_EDGE_RANGE)
        with self._db.transaction() as conn:
            for key, value in changes.items():
                conn.execute("INSERT INTO tagging_options (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, str(value)))
        return self.get()
