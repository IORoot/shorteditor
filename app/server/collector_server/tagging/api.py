from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Response

from collector_server.shared.camel_model import CamelModel

from .folder_repository import FolderAlreadyListed, TaggingFolder, TaggingFolderRepository


class NewFolder(CamelModel):
    path: str


def _checked_path(raw: str) -> str:
    """The folder's path in one form, so the same folder cannot be listed twice. Raises ValueError with a message for the user."""
    expanded = os.path.expanduser(raw.strip())
    if not expanded or not os.path.isabs(expanded):
        raise ValueError("Enter the full path of a folder, starting with /")
    path = os.path.normpath(expanded)
    if not os.path.exists(path):
        raise ValueError("That folder does not exist")
    if not os.path.isdir(path):
        raise ValueError("That is not a folder")
    return path


def build_tagging_router(folders: TaggingFolderRepository) -> APIRouter:
    router = APIRouter(prefix="/api/tagging", tags=["tagging"])

    @router.get("/folders", response_model=list[TaggingFolder])
    def list_folders() -> list[TaggingFolder]:
        return folders.list()

    @router.post("/folders", response_model=TaggingFolder, status_code=201)
    def add_folder(new: NewFolder) -> TaggingFolder:
        try:
            return folders.add(_checked_path(new.path))
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except FolderAlreadyListed as error:
            raise HTTPException(status_code=409, detail="That folder is already in the list") from error

    @router.delete("/folders/{folder_id}", status_code=204)
    def remove_folder(folder_id: int) -> Response:
        if not folders.remove(folder_id):
            raise HTTPException(status_code=404, detail="That folder is not in the list")
        return Response(status_code=204)

    return router
