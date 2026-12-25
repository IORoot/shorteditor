from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from collector_server.shared.errors import guarded
from collector_server.shared.templates import SavedTemplate, Shape
from collector_server.shared.camel_model import CamelModel

from .service import TemplateService

Id = Annotated[int, Path(ge=1, le=2**63 - 1)]


class TemplateCreate(CamelModel):
    name: str
    shape: Shape


class TemplateSave(CamelModel):
    name: str
    shape: Shape
    layers: list[dict] = []
    grid: dict | None = None


class TemplateSummary(CamelModel):
    id: int
    name: str
    shape: Shape


def build_router(service: TemplateService) -> APIRouter:
    router = APIRouter(prefix="/api/templates")

    @router.get("", response_model=list[TemplateSummary])
    def list_templates() -> list[TemplateSummary]:
        return [TemplateSummary(id=item.id, name=item.name, shape=item.shape) for item in service.list()]

    @router.post("", response_model=SavedTemplate, status_code=201)
    def create(request: TemplateCreate) -> SavedTemplate:
        return guarded(lambda: service.create(request.model_dump()))

    @router.get("/{template_id}", response_model=SavedTemplate)
    def detail(template_id: Id) -> SavedTemplate:
        return guarded(lambda: service.require(template_id))

    @router.put("/{template_id}", response_model=SavedTemplate)
    def save(template_id: Id, request: TemplateSave) -> SavedTemplate:
        return guarded(lambda: service.save(template_id, request.model_dump()))

    return router
