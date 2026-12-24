from __future__ import annotations

import json
from pathlib import Path

from collector_server.shared.errors import InvalidInputError, NotFoundError
from collector_server.shared.templates import SHAPE_SIZE, GridSettings, SavedTemplate, TextLayer

from .overlay import make_overlay_clip
from .store import TemplateStore

_SHAPES = set(SHAPE_SIZE)


class TemplateService:
    def __init__(self, store: TemplateStore, ui_origin: str = "http://127.0.0.1:8000") -> None:
        self._store = store
        self._ui_origin = ui_origin.rstrip("/")

    def list(self) -> list[SavedTemplate]:
        return self._store.list()

    def get(self, template_id: int) -> SavedTemplate | None:
        return self._store.get(template_id)

    def require(self, template_id: int) -> SavedTemplate:
        found = self.get(template_id)
        if found is None:
            raise NotFoundError(f"There is no template {template_id}")
        return found

    def create(self, data: dict) -> SavedTemplate:
        name = str(data.get("name") or "").strip()
        shape = data.get("shape")
        if not name:
            raise InvalidInputError("A template needs a name")
        if shape not in _SHAPES:
            raise InvalidInputError("Choose a shape: 9:16, 4:5, 1:1 or 16:9")
        return self._store.create(name, shape)

    def save(self, template_id: int, data: dict) -> SavedTemplate:
        name = str(data.get("name") or "").strip()
        shape = data.get("shape")
        if not name:
            raise InvalidInputError("A template needs a name")
        if shape not in _SHAPES:
            raise InvalidInputError("Choose a shape: 9:16, 4:5, 1:1 or 16:9")
        layers = [TextLayer.model_validate(item) for item in data.get("layers") or []]
        current = self.require(template_id)
        grid = GridSettings.model_validate(data["grid"]) if data.get("grid") is not None else current.grid
        return self._store.save(template_id, name, shape, layers, grid)

    def draw_overlay(self, template: SavedTemplate, *, width: int, height: int, fps: float, seconds: float, out: str) -> None:
        payload = {
            "shape": template.shape,
            "width": width,
            "height": height,
            "layers": [layer.model_dump(by_alias=True) for layer in template.layers],
        }
        make_overlay_clip(
            f"{self._ui_origin}/template-render.html",
            Path(out),
            width=width,
            height=height,
            fps=fps,
            seconds=seconds,
            pages=1,
            origin=self._ui_origin,
            prepare=f"setTemplate({json.dumps(payload)})",
        )
