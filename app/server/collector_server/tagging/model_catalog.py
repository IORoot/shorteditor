from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.clock import Clock
from collector_server.shared.openrouter import OpenRouterError, VisionModel

CACHE_FOR = timedelta(hours=1)
FALLBACK_MODELS = [
    VisionModel(id="nvidia/nemotron-3.5-super-vl", name="NVIDIA Nemotron 3.5 Super VL", video=True),
]
FALLBACK_NOTE = "The live list of models could not be loaded, so only a short built-in list is shown. You can still type any model id."


class ModelSuggestions(CamelModel):
    models: list[VisionModel]
    note: str | None = None


class ModelCatalog:
    """The vision models offered as suggestions on the Tagging tab. A loaded list is kept for an hour; a failure is not kept."""

    def __init__(self, fetch: Callable[[], list[VisionModel]], clock: Clock) -> None:
        self._fetch, self._clock = fetch, clock
        self._kept: tuple[datetime, list[VisionModel]] | None = None

    def suggestions(self) -> ModelSuggestions:
        now = self._clock.now()
        if self._kept is not None and now - self._kept[0] < CACHE_FOR:
            return ModelSuggestions(models=self._kept[1])
        try:
            models = self._fetch()
        except (OpenRouterError, ValueError, OSError):
            models = []
        if not isinstance(models, list) or not all(isinstance(model, VisionModel) for model in models):
            models = []  # not a usable list: treated as a failed fetch
        if not models:
            return ModelSuggestions(models=FALLBACK_MODELS, note=FALLBACK_NOTE)
        self._kept = (now, models)
        return ModelSuggestions(models=models)
