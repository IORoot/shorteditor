from __future__ import annotations

import os
from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Response

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.clock import Clock

from .file_repository import FileRepository
from .folder_repository import FolderAlreadyListed, TaggingFolder, TaggingFolderRepository
from .tag_repository import InvalidTagName, Tag, TagNameClash, TagNotFound, TagRepository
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


class TagList(CamelModel):
    tags: list[Tag]
    vocabulary_version: int


class NewTag(CamelModel):
    # A missing name is treated like an empty one, so both get the same plain 400 message.
    name: str = ""
    offered: bool = True


class TagChange(CamelModel):
    name: str | None = None
    offered: bool | None = None


class NewAlias(CamelModel):
    alias: str = ""


def build_tagging_router(folders: TaggingFolderRepository, files: FileRepository, tags: TagRepository, clock: Clock) -> APIRouter:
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

    def _tag_call(action: Callable[[], Tag]) -> Tag:
        try:
            return action()
        except InvalidTagName as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except TagNameClash as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except TagNotFound as error:
            raise HTTPException(status_code=404, detail="That tag is not in the list") from error

    @router.get("/tags", response_model=TagList)
    def list_tags(search: str | None = None) -> TagList:
        found, version = tags.list_with_version(search)
        return TagList(tags=found, vocabulary_version=version)

    @router.post("/tags", response_model=Tag, status_code=201)
    def add_tag(new: NewTag) -> Tag:
        return _tag_call(lambda: tags.create(new.name, offered=new.offered))

    @router.patch("/tags/{tag_id}", response_model=Tag)
    def change_tag(tag_id: int, change: TagChange) -> Tag:
        return _tag_call(lambda: tags.update(tag_id, name=change.name, offered=change.offered))

    @router.post("/tags/{tag_id}/aliases", response_model=Tag, status_code=201)
    def add_alias(tag_id: int, new: NewAlias) -> Tag:
        return _tag_call(lambda: tags.add_alias(tag_id, new.alias))

    @router.delete("/tags/{tag_id}/aliases/{alias}", response_model=Tag)
    def remove_alias(tag_id: int, alias: str) -> Tag:
        return _tag_call(lambda: tags.remove_alias(tag_id, alias))

    return router
