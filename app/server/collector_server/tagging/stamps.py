from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from collector_server.shared.camel_model import CamelModel

from .media_files import MediaKind
from .options_repository import ENGINE_APPLE, VIDEO_FRAME_MODE_SPREAD, VIDEO_INPUT_PROXY, TaggingOptions, TaggingOptionsRepository
from .proxy_video import PROXY_QUALITIES, proxy_settings
from .tag_repository import TagRepository

ENGINE_OPENROUTER = "openrouter"  # the engine named in the stamp of a file the AI model tagged (the option for it is ENGINE_AI)
APPLE_MODEL_NAME = "apple-vision"  # the stamp always has a model, so an Apple tagged file names the classifier

REASON_ENGINE = "tagged with another engine"
REASON_MODEL = "tagged with another model"
REASON_VOCABULARY = "tagged before the tag list changed"
REASON_IMAGE_SETTINGS = "tagged with different image settings"
REASON_VIDEO_SETTINGS = "tagged with different video settings"
REASON_NO_STAMP = "tagged before settings were recorded"


class TaggingStamp(CamelModel):
    """How a file's tags were made, so later work can tell which files are out of date."""

    engine: str
    model: str
    vocabulary_version: int
    input_settings: dict[str, Any]
    tagged_at: str


def settings_text(settings: Mapping[str, Any]) -> str:
    """The input settings as stored and compared: JSON with the keys in order, so equal settings are equal text."""
    return json.dumps(settings, sort_keys=True)


def input_settings(kind: MediaKind, options: TaggingOptions) -> dict[str, Any] | None:
    """The input settings a file of this kind is stamped with when tagged under these options. None for a video the options cannot tag (Apple Vision never takes a proxy).

    Only what the file's own input depends on is in it: an image does not carry the video options, and a video sent as a proxy does not carry the frame
    options or the image edge. The tags per file and the threshold are not in it: they change which tags are applied, not what was looked at."""
    engine = {"engine": ENGINE_APPLE} if options.engine == ENGINE_APPLE else {}
    if kind == "image":
        return {**engine, "kind": "image", "maxEdge": options.image_max_edge}
    if options.video_input == VIDEO_INPUT_PROXY:
        return None if options.engine == ENGINE_APPLE else proxy_settings(PROXY_QUALITIES[options.proxy_quality])
    if options.video_frame_mode == VIDEO_FRAME_MODE_SPREAD:
        return {**engine, "kind": "video", "mode": VIDEO_FRAME_MODE_SPREAD, "frames": options.video_frame_count, "maxEdge": options.image_max_edge}
    return {**engine, "kind": "video", "mode": options.video_frame_mode, "position": options.video_frame_position, "maxEdge": options.image_max_edge}


def engine_and_model(options: TaggingOptions, pipeline_model: str) -> tuple[str, str]:
    """The engine and model named in the stamp: the chosen model, else the pipeline's, for the AI model; the classifier for Apple Vision."""
    if options.engine == ENGINE_APPLE:
        return ENGINE_APPLE, APPLE_MODEL_NAME
    return ENGINE_OPENROUTER, options.model or pipeline_model


@dataclass(frozen=True)
class StampKey:
    """What a file of one kind would be stamped with if tagged now, to compare a stored stamp with."""

    engine: str
    model: str
    vocabulary_version: int | None  # None: not compared. Apple Vision's labels do not depend on the tag list
    settings: str  # settings_text of the input settings


CurrentStamps = Mapping[MediaKind, StampKey]  # the kinds with a stamp now; a kind that cannot be tagged under the options is left out


def current_stamps(options: TaggingOptions, pipeline_model: str, vocabulary_version: int) -> CurrentStamps:
    engine, model = engine_and_model(options, pipeline_model)
    compared_version = None if engine == ENGINE_APPLE else vocabulary_version
    found: dict[MediaKind, StampKey] = {}
    for kind in ("image", "video"):
        settings = input_settings(kind, options)
        if settings is not None:
            found[kind] = StampKey(engine, model, compared_version, settings_text(settings))
    return found


class StampPolicy:
    """The stamp a file would get now, from the stored options, the vocabulary version and the pipeline's model. It calls no model."""

    def __init__(self, options: TaggingOptionsRepository, tags: TagRepository, pipeline_model: Callable[[], str]) -> None:
        self._options, self._tags, self._pipeline_model = options, tags, pipeline_model

    def current(self) -> CurrentStamps:
        return current_stamps(self._options.get(), self._pipeline_model(), self._tags.vocabulary_version())


@dataclass(frozen=True)
class Staleness:
    stale: bool
    reason: str | None  # why, in plain words; None when the file is not out of date


CURRENT = Staleness(stale=False, reason=None)


def staleness(kind: MediaKind, stored: TaggingStamp | None, current: CurrentStamps) -> Staleness:
    """Whether a tagged, not missing file is out of date, and why. A kind with no stamp now (it cannot be tagged under these options) is not called out of date."""
    key = current.get(kind)
    if key is None:
        return CURRENT
    if stored is None:
        return Staleness(True, REASON_NO_STAMP)
    if stored.engine != key.engine:
        return Staleness(True, REASON_ENGINE)
    if stored.model != key.model:
        return Staleness(True, REASON_MODEL)
    if key.vocabulary_version is not None and stored.vocabulary_version != key.vocabulary_version:
        return Staleness(True, REASON_VOCABULARY)
    if settings_text(stored.input_settings) != key.settings:
        return Staleness(True, REASON_IMAGE_SETTINGS if kind == "image" else REASON_VIDEO_SETTINGS)
    return CURRENT
