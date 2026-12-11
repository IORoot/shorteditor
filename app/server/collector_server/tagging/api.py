from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import cast

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from collector_server.shared.camel_model import CamelModel
from collector_server.shared.clock import Clock

from .file_cursor import DEFAULT_SORT, DIRECTIONS, SORT_KEYS, BadFileCursor, SortKey, decode_cursor
from .file_repository import FILE_FILTERS, TAG_FILTERS, FileListing, FilePage, FileQuery, FileRepository, StatusFilter, TagFilter
from .media_files import MEDIA_KINDS, MediaKind
from .folder_repository import FolderAlreadyListed, TaggingFolder, TaggingFolderRepository
from .model_catalog import ModelCatalog, ModelSuggestions
from .options_repository import InvalidOption, TaggingOptions, TaggingOptionsRepository, checked_concurrency
from .proxy_cache import ProxyCache, ProxyCacheCleared, ProxyCacheStats
from .proposal_queue import AddAsNewTag, ApprovalChoice, BadProposalCursor, ProposalNotFound, ProposalPage, ProposalQueue, RewriteTo, UseSuggestion
from .tag_repository import InvalidTagName, Tag, TagNameClash, TagNotFound, TagRepository
from .review_queue import BadCursor, NotWaitingForReview, ReviewPage, ReviewQueue
from .run_manager import RunManager, RunPreview, RunRefused, RunView
from .run_store import MODE_PENDING, RUN_MODES, RunMode
from .missing_files import MissingFiles, MissingFilesCleared
from .scanner import FolderScanner, FolderUnreadable, ScanResult
from .tagger import Tagger, TaggingError
from .original_media import serve_original
from .picture_cache import Picture
from .previews import PreviewCache
from .thumbnails import ThumbnailCache
from .unused_tags import UnusedTagList, UnusedTags, UnusedTagsRemoved

MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 50
FILE_PAGE_SIZE = MAX_PAGE_SIZE  # the file list is paged at the largest size


class FolderListing(TaggingFolder):
    pending_count: int  # files waiting to be tagged, not counting the missing ones
    stale_count: int  # tagged files whose settings are out of date, not counting the missing ones
    missing_count: int


class MissingFilesCount(CamelModel):
    count: int  # every missing file, which is what clearing removes, whether or not its folder is still on the list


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


_BAD_IDS = "Send ids as a list of whole numbers, or send no body to delete every unused tag"


def _ids_from(raw: bytes) -> list[int] | None:
    """The tag ids a deletion names: None (every unused tag) for no body or an object without ids. Raises ValueError, with a message for the user, for
    anything else: JSON null, a body that is not an object, ids that are null or not a list of whole numbers (true, 1.0 and "7" are not)."""
    if not raw.strip():
        return None
    try:
        body = json.loads(raw)
    except ValueError as error:
        raise ValueError(_BAD_IDS) from error
    if not isinstance(body, dict):
        raise ValueError(_BAD_IDS)
    if "ids" not in body:
        return None
    ids = body["ids"]
    if not isinstance(ids, list) or any(type(tag_id) is not int for tag_id in ids):
        raise ValueError(_BAD_IDS)
    return ids


class NewAlias(CamelModel):
    alias: str = ""


class OptionsChange(CamelModel):
    max_tags: int | None = None
    image_max_edge: int | None = None
    threshold: object = None  # a number from 0 to 1; anything else is refused with a 400 when applied
    video_frame_mode: object = None  # "spread" or "single"; anything else is refused with a 400 when applied
    video_frame_count: int | None = None
    video_frame_position: object = None  # a number from 0 to 100; anything else is refused with a 400 when applied
    video_input: object = None  # "frames" or "proxy"; anything else is refused with a 400 when applied
    proxy_quality: object = None  # "low", "medium" or "high"; anything else is refused with a 400 when applied
    model: object = None  # text; null or empty clears the choice; leaving it out keeps it. Anything else is refused with a 400 when applied.
    concurrency: object = None  # a whole number from 1 to 8; anything else, null included, is refused with a 400 when applied
    auto_resume: object = None  # true or false; anything else is refused with a 400 when applied


class RunStart(CamelModel):
    mode: object = None  # "pending" (the default), "retag" (tagged files that are out of date) or "all" (both); anything else is refused with a 400 when applied


class ReviewTotal(CamelModel):
    total: int


class ReviewChanged(ReviewTotal):
    changed: int


class ProposalDecision(CamelModel):
    # The tag to make the proposed wording another name of; null adds it as a tag of its own. Leaving it out uses the model's suggestion.
    primary_tag_id: int | None = None


class OptionsView(TaggingOptions):
    # What tagging uses while no model is chosen: the model the pipeline uses.
    default_model: str


def build_tagging_router(
    folders: TaggingFolderRepository, files: FileRepository, tags: TagRepository, options: TaggingOptionsRepository, tagger: Tagger, clock: Clock, models: ModelCatalog,
    review: ReviewQueue, proposals: ProposalQueue, proxies: ProxyCache, runs: RunManager,
    missing_files: MissingFiles, unused_tags: UnusedTags, thumbnails: ThumbnailCache, previews: PreviewCache,
) -> APIRouter:
    scanner = FolderScanner(files, clock)
    router = APIRouter(prefix="/api/tagging", tags=["tagging"])

    @router.get("/folders", response_model=list[FolderListing])
    def list_folders() -> list[FolderListing]:
        pending, missing, stale = files.pending_counts(), files.missing_counts(), files.stale_counts(tagger.current_stamps())
        return [FolderListing(id=f.id, path=f.path, pending_count=pending.get(f.id, 0), stale_count=stale.get(f.id, 0), missing_count=missing.get(f.id, 0)) for f in folders.list()]

    @router.post("/folders", response_model=FolderListing, status_code=201)
    def add_folder(new: NewFolder) -> FolderListing:
        try:
            added = folders.add(_checked_path(new.path))
            return FolderListing(id=added.id, path=added.path, pending_count=0, stale_count=0, missing_count=0)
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
        except FolderUnreadable as error:
            raise HTTPException(status_code=400, detail=f"That folder could not be read ({error.reason}), so nothing was marked missing") from error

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

    # Before any route with a tag id in its path, so "unused" is never taken for one.
    @router.get("/tags/unused", response_model=UnusedTagList)
    def list_unused_tags() -> UnusedTagList:
        return unused_tags.list()

    @router.delete("/tags/unused", response_model=UnusedTagsRemoved)
    async def delete_unused_tags(request: Request) -> UnusedTagsRemoved:
        try:
            ids = _ids_from(await request.body())
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return await run_in_threadpool(unused_tags.delete, ids)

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

    # Before any route with a file id in its path, so "missing" is never taken for one.
    @router.delete("/files/missing", response_model=MissingFilesCleared)
    def clear_missing_files(folder_id: int | None = Query(None, alias="folderId")) -> MissingFilesCleared:
        return missing_files.clear(folder_id)

    @router.get("/files/missing/count", response_model=MissingFilesCount)
    def count_missing_files() -> MissingFilesCount:
        return MissingFilesCount(count=files.missing_count())

    @router.get("/files", response_model=FilePage)
    def list_files(
        folder_id: int | None = Query(None, alias="folderId"), status: str | None = None, kind: str | None = None,
        tag: int | None = None, tag_state: str = Query("any", alias="tagState"), subtree: bool = False,
        missing: bool | None = None, stale: bool | None = None,
        sort: str | None = None, direction: str | None = None, cursor: str | None = None,
        before: int | None = None, limit: int = FILE_PAGE_SIZE,
    ) -> FilePage:
        """The files, a page at a time. `cursor` is the nextCursor of the page before. Sorted by `sort` (dateAdded, name, size, status or tagCount);
        `direction` is asc or desc, and without a sort the list is newest first. `before` is the older list's file id ceiling, only for the default order."""
        if status is not None and status not in FILE_FILTERS:
            raise HTTPException(status_code=400, detail=f"Status must be one of: {', '.join(FILE_FILTERS)}")
        if kind is not None and kind not in MEDIA_KINDS:
            raise HTTPException(status_code=400, detail=f"Kind must be one of: {', '.join(MEDIA_KINDS)}")
        if tag_state not in TAG_FILTERS:
            raise HTTPException(status_code=400, detail=f"Tag state must be one of: {', '.join(TAG_FILTERS)}")
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise HTTPException(status_code=400, detail=f"Limit must be between 1 and {MAX_PAGE_SIZE}")
        if sort is not None and sort not in SORT_KEYS:
            raise HTTPException(status_code=400, detail=f"Sort must be one of: {', '.join(SORT_KEYS)}")
        if direction is not None and direction not in DIRECTIONS:
            raise HTTPException(status_code=400, detail="Direction must be asc or desc")
        if subtree and folder_id is None:
            raise HTTPException(status_code=400, detail="Subtree needs a folder")
        if before is not None and (cursor is not None or sort is not None or direction is not None):
            raise HTTPException(status_code=400, detail="Before is only for the default order; use cursor instead")
        chosen = cast(SortKey, sort or DEFAULT_SORT)
        descending = direction == "desc" if direction is not None else sort is None  # newest first by default, ascending once a sort is asked for
        after = None
        if cursor is not None:
            try:
                after = decode_cursor(cursor)
            except BadFileCursor as error:
                raise HTTPException(status_code=400, detail="That cursor is not one this list gave out") from error
            if after.sort != chosen or after.descending != descending:
                raise HTTPException(status_code=400, detail="That cursor belongs to a different sort or direction")
        query = FileQuery(
            folder_id=folder_id, subtree=subtree, status=cast(StatusFilter | None, status), kind=cast(MediaKind | None, kind), tag_id=tag,
            tag_state=cast(TagFilter, tag_state), missing=missing, stale=stale, sort=chosen, descending=descending, after=after, before=before, limit=limit,
        )
        return files.page(query, current=tagger.current_stamps())

    def _cached_picture(request: Request, picture: Picture) -> Response:
        """A JPEG picture, revalidated on each request (no-cache with an ETag), so a changed file is never shown from the browser's own copy; a request
        that sends the ETag back gets 304 when it still matches."""
        etag = f'"{picture.tag}"'
        headers = {"Cache-Control": "private, no-cache", "ETag": etag}
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
        return Response(content=picture.data, media_type="image/jpeg", headers=headers)

    @router.get("/files/{file_id}/thumbnail", response_class=Response, responses={404: {"description": "No thumbnail: the file is missing or no picture can be taken from it"}})
    def file_thumbnail(file_id: int, request: Request) -> Response:
        """A JPEG of the file, 320 pixels wide, made the first time it is asked for and kept until the file changes. The file is found by its id only;
        its path comes from the database, and any other query parameter is ignored."""
        file = files.get(file_id)
        thumbnail = None if file is None or file.missing else thumbnails.read_or_make(file)
        if thumbnail is None:
            raise HTTPException(status_code=404, detail="There is no thumbnail for that file")
        return _cached_picture(request, thumbnail)

    @router.get("/files/{file_id}/preview", response_class=Response, responses={404: {"description": "No preview: the file is missing or no picture can be taken from it"}})
    def file_preview(file_id: int, request: Request) -> Response:
        """A JPEG of the file, no larger than 1600 pixels on its longest side: an image as it is, or a video's frame from 3 seconds in (its middle when it is
        3 seconds or shorter). Made the first time it is asked for and kept until the file changes. Found by id only, as the thumbnail is."""
        file = files.get(file_id)
        preview = None if file is None or file.missing else previews.read_or_make(file)
        if preview is None:
            raise HTTPException(status_code=404, detail="There is no preview for that file")
        return _cached_picture(request, preview)

    @router.get("/files/{file_id}/media", response_class=Response, responses={404: {"description": "The file is missing or not on disk"}, 416: {"description": "The byte range lies past the end of the file"}})
    def file_media(file_id: int, request: Request) -> Response:
        """The original file's bytes, read only, for playback: the whole file, or the byte range a Range header asks for (206). Found by id only, and
        only for a registered file on disk that is not a link."""
        file = files.get(file_id)
        served = None if file is None or file.missing else serve_original(file, request.headers.get("range"))
        if served is None:
            raise HTTPException(status_code=404, detail="There is no file to play for that id")
        return served

    @router.post("/files/{file_id}/tag", response_model=FileListing)
    def tag_file(file_id: int) -> FileListing:
        if runs.is_being_tagged(file_id):
            raise HTTPException(status_code=409, detail="That file is being tagged by the current run")
        try:
            return tagger.tag(file_id)
        except TaggingError as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error

    def _options_view() -> OptionsView:
        return OptionsView(**options.get().model_dump(), default_model=tagger.pipeline_model())

    @router.get("/options", response_model=OptionsView)
    def get_options() -> OptionsView:
        return _options_view()

    @router.patch("/options", response_model=OptionsView)
    def change_options(change: OptionsChange) -> OptionsView:
        if change.model is not None and not isinstance(change.model, str):
            raise HTTPException(status_code=400, detail="Model must be text")
        try:
            if "concurrency" in change.model_fields_set:  # null is not "leave it": the others ignore null, but a sent concurrency must be a number
                checked_concurrency(change.concurrency)
            options.update(
                max_tags=change.max_tags, image_max_edge=change.image_max_edge, threshold=change.threshold, model=change.model,
                video_frame_mode=change.video_frame_mode, video_frame_count=change.video_frame_count, video_frame_position=change.video_frame_position,
                video_input=change.video_input, proxy_quality=change.proxy_quality, concurrency=change.concurrency, auto_resume=change.auto_resume,
                clear_model="model" in change.model_fields_set and change.model is None,
            )
        except InvalidOption as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return _options_view()

    def _run_call(action: Callable[[], RunView]) -> RunView:
        try:
            return action()
        except RunRefused as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error

    def _checked_mode(raw: object) -> RunMode:
        for mode in RUN_MODES:
            if raw == mode:
                return mode
        raise HTTPException(status_code=400, detail=f"Mode must be one of: {', '.join(RUN_MODES)}")

    @router.get("/runs/preview", response_model=RunPreview)
    def preview_run(mode: str = MODE_PENDING) -> RunPreview:
        return runs.preview(_checked_mode(mode))

    @router.post("/runs", response_model=RunView, status_code=201)
    def start_run(start: RunStart | None = None) -> RunView:
        mode = _checked_mode(start.mode) if start is not None and "mode" in start.model_fields_set else MODE_PENDING
        return _run_call(lambda: runs.start(mode))

    @router.get("/runs/current", response_model=RunView | None)
    def current_run() -> RunView | None:
        return runs.current()

    @router.post("/runs/current/pause", response_model=RunView)
    def pause_run() -> RunView:
        return _run_call(runs.pause)

    @router.post("/runs/current/resume", response_model=RunView)
    def resume_run() -> RunView:
        return _run_call(runs.resume)

    @router.post("/runs/current/stop", response_model=RunView)
    def stop_run() -> RunView:
        return _run_call(runs.stop)

    @router.get("/review", response_model=ReviewPage)
    def list_review(before: str | None = None, limit: int = DEFAULT_PAGE_SIZE) -> ReviewPage:
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise HTTPException(status_code=400, detail=f"Limit must be between 1 and {MAX_PAGE_SIZE}")
        try:
            return review.page(before=before, limit=limit)
        except BadCursor as error:
            raise HTTPException(status_code=400, detail="That place in the review queue is not valid") from error

    def _review_one(action: Callable[[int, int], int], file_id: int, tag_id: int) -> ReviewTotal:
        try:
            return ReviewTotal(total=action(file_id, tag_id))
        except NotWaitingForReview as error:
            raise HTTPException(status_code=404, detail="That tag is not waiting for review") from error

    # The proposal routes come first: the review routes below would otherwise take "proposals" for a file id.
    @router.get("/review/proposals", response_model=ProposalPage)
    def list_proposals(before: str | None = None, limit: int = DEFAULT_PAGE_SIZE) -> ProposalPage:
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise HTTPException(status_code=400, detail=f"Limit must be between 1 and {MAX_PAGE_SIZE}")
        try:
            return proposals.page(before=before, limit=limit)
        except BadProposalCursor as error:
            raise HTTPException(status_code=400, detail="That place in the proposed tags is not valid") from error

    def _decide_proposal(action: Callable[[], int]) -> ReviewTotal:
        try:
            return ReviewTotal(total=action())
        except ProposalNotFound as error:
            raise HTTPException(status_code=404, detail="That proposed tag is not waiting for review") from error
        except TagNotFound as error:
            raise HTTPException(status_code=404, detail="That tag is not in the list") from error
        except TagNameClash as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except InvalidTagName as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @router.post("/review/proposals/{name}/approve", response_model=ReviewTotal)
    def approve_proposal(name: str, decision: ProposalDecision | None = None) -> ReviewTotal:
        choice: ApprovalChoice = UseSuggestion()
        if decision is not None and "primary_tag_id" in decision.model_fields_set:
            choice = AddAsNewTag() if decision.primary_tag_id is None else RewriteTo(decision.primary_tag_id)
        return _decide_proposal(lambda: proposals.approve(name, choice))

    @router.post("/review/proposals/{name}/reject", response_model=ReviewTotal)
    def reject_proposal(name: str) -> ReviewTotal:
        return _decide_proposal(lambda: proposals.reject(name))

    @router.post("/review/approve-all", response_model=ReviewChanged)
    def approve_all(file_id: int | None = Query(None, alias="fileId")) -> ReviewChanged:
        changed = review.approve_all(file_id)
        return ReviewChanged(changed=changed, total=review.total())

    @router.post("/review/reject-all", response_model=ReviewChanged)
    def reject_all(file_id: int | None = Query(None, alias="fileId")) -> ReviewChanged:
        changed = review.reject_all(file_id)
        return ReviewChanged(changed=changed, total=review.total())

    @router.post("/review/{file_id}/{tag_id}/approve", response_model=ReviewTotal)
    def approve(file_id: int, tag_id: int) -> ReviewTotal:
        return _review_one(review.approve, file_id, tag_id)

    @router.post("/review/{file_id}/{tag_id}/reject", response_model=ReviewTotal)
    def reject(file_id: int, tag_id: int) -> ReviewTotal:
        return _review_one(review.reject, file_id, tag_id)

    @router.get("/proxies", response_model=ProxyCacheStats)
    def proxy_cache() -> ProxyCacheStats:
        return proxies.stats()

    @router.delete("/proxies", response_model=ProxyCacheCleared)
    def clear_proxy_cache() -> ProxyCacheCleared:
        return proxies.clear()

    @router.get("/models", response_model=ModelSuggestions)
    def list_models() -> ModelSuggestions:
        return models.suggestions()

    return router
