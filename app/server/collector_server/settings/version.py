from __future__ import annotations

import os

from fastapi import APIRouter

from collector_server.shared.camel_model import CamelModel

IMAGE_SHA_ENV = "SHORT_EDITOR_IMAGE_SHA"  # baked into the image at build time: the commit it was built from
BUILD_NUMBER_ENV = "SHORT_EDITOR_BUILD_NUMBER"  # baked into the image at build time: the build workflow's run number
DEV_IMAGE_SHA = "dev"  # marks a development build with no image. Never a real commit sha: backups made here name it so


class VersionInfo(CamelModel):
    commit: str | None  # the full commit sha the image was built from; None for a development build
    build: int | None  # the build number of the image; None when the image has none


def read_version() -> VersionInfo:
    sha = (os.environ.get(IMAGE_SHA_ENV) or "").strip()
    number = (os.environ.get(BUILD_NUMBER_ENV) or "").strip()
    return VersionInfo(commit=None if sha in ("", DEV_IMAGE_SHA) else sha, build=int(number) if number.isdigit() else None)


def build_version_router() -> APIRouter:
    router = APIRouter(prefix="/api/settings", tags=["settings"])

    @router.get("/version")
    def version() -> VersionInfo:
        return read_version()

    return router
