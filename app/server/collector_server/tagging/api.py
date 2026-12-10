from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Response

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.clock import Clock

from .file_repository import FileRepository
from .folder_repository import FolderAlreadyListed, TaggingFolder, TaggingFolderRepository
from .scanner import FolderMissing, FolderScanner, ScanResult


class FolderListing(TaggingFolder):
    pending_count: int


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


def build_tagging_router(folders: TaggingFolderRepository, files: FileRepository, clock: Clock) -> APIRouter:
    scanner = FolderScanner(files, clock)
    router = APIRouter(prefix="/api/tagging", tags=["tagging"])

    @router.get("/folders", response_model=list[FolderListing])
    def list_folders() -> list[FolderListing]:
        pending = files.pending_counts()
        return [FolderListing(id=f.id, path=f.path, pending_count=pending.get(f.id, 0)) for f in folders.list()]

    @router.post("/folders", response_model=FolderListing, status_code=201)
    def add_folder(new: NewFolder) -> FolderListing:
        try:
            added = folders.add(_checked_path(new.path))
            return FolderListing(id=added.id, path=added.path, pending_count=0)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except FolderAlreadyListed as error:
            raise HTTPException(status_code=409, detail="That folder is already in the list") from error

    @router.delete("/folders/{folder_id}", status_code=204)
    def remove_folder(folder_id: int) -> Response:
        if not folders.remove(folder_id):
            raise HTTPException(status_code=404, detail="That folder is not in the list")
        return Response(status_code=204)

    @router.post("/folders/{folder_id}/scan", response_model=ScanResult)
    def scan_folder(folder_id: int) -> ScanResult:
        folder = folders.get(folder_id)
        if folder is None:
            raise HTTPException(status_code=404, detail="That folder is not in the list")
        try:
            return scanner.scan(folder)
        except FolderMissing as error:
            raise HTTPException(status_code=400, detail="That folder is no longer on disk") from error

    return router
