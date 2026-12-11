from __future__ import annotations

import os
import re
import stat
from collections.abc import Iterator

from fastapi import Response
from starlette.responses import StreamingResponse

from .file_repository import TaggedFile
from .picture_cache import has_link, version_of

CHUNK_BYTES = 1 << 20  # read and sent a megabyte at a time
_CONTENT_TYPES = {
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
    ".mts": "video/mp2t", ".mxf": "application/mxf",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
    ".tif": "image/tiff", ".tiff": "image/tiff", ".heic": "image/heic",
}
_BYTE_RANGE = re.compile(r"bytes=([0-9]*)-([0-9]*)")  # the one form served: a single range in bytes


class UnsatisfiableRange(Exception):
    """The range asked for lies past the end of the file, or the file is empty."""


def content_type(path: str) -> str:
    return _CONTENT_TYPES.get(os.path.splitext(path)[1].lower(), "application/octet-stream")


def byte_span(header: str | None, size: int) -> tuple[int, int] | None:
    """The first and last byte (both inclusive) that a Range header asks for, or None when the whole file is to be sent: there is no header, or it
    is one this server does not serve (several ranges, another unit, or a range that runs backwards). Raises UnsatisfiableRange when the range lies
    past the end, or the file is empty."""
    if header is None:
        return None
    match = _BYTE_RANGE.fullmatch(header.strip())
    if match is None or (not match.group(1) and not match.group(2)):
        return None
    first, last = match.group(1), match.group(2)
    if not first:  # the last N bytes
        count = int(last)
        if count == 0 or size == 0:
            raise UnsatisfiableRange()
        return max(0, size - count), size - 1
    start = int(first)
    if start >= size:
        raise UnsatisfiableRange()
    if last and int(last) < start:
        return None
    return start, (min(int(last), size - 1) if last else size - 1)


def _open_regular_file(path: str) -> int | None:
    """A descriptor for the file, when the path is a regular file with no link anywhere on the way to it, and it can be opened. The file is opened
    without following a link, so one put in place after the check is refused too. The caller closes the descriptor."""
    if has_link(path):
        return None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        if stat.S_ISREG(os.fstat(descriptor).st_mode):
            return descriptor
    except OSError:
        pass
    os.close(descriptor)
    return None


def _checked_status(path: str) -> os.stat_result | None:
    """The status of the file when it can be opened as a regular file, or None. It is opened only to check, and closed again at once, so a
    response that is built and never sent holds nothing open."""
    descriptor = _open_regular_file(path)
    if descriptor is None:
        return None
    try:
        return os.fstat(descriptor)
    finally:
        os.close(descriptor)


def _chunks(path: str, start: int, length: int) -> Iterator[bytes]:
    """The bytes from `start` for `length` bytes, read a chunk at a time. The file is opened only when the first chunk is asked for, and closed
    when the last chunk is sent, or when this is stopped; a response that is never streamed opens nothing."""
    descriptor = _open_regular_file(path)
    if descriptor is None:  # the file went away or became a link after the response was made: nothing more is sent
        return
    try:
        position, remaining = start, length
        while remaining > 0:
            chunk = os.pread(descriptor, min(CHUNK_BYTES, remaining), position)
            if not chunk:
                break
            position += len(chunk)
            remaining -= len(chunk)
            yield chunk
    finally:
        os.close(descriptor)


def serve_original(file: TaggedFile, range_header: str | None) -> Response | None:
    """The original file's bytes, read only: all of them, or the one range asked for (206), or 416 when the range lies past the end. None when the
    file is not on disk as a regular file, or a link is on the way to it. Nothing is written to the file or beside it."""
    status = _checked_status(file.path)
    if status is None:
        return None
    size = status.st_size
    headers = {"Cache-Control": "private, no-cache", "ETag": f'"{version_of(file, status)}"', "Accept-Ranges": "bytes"}
    try:
        span = byte_span(range_header, size)
    except UnsatisfiableRange:
        return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
    kind = content_type(file.path)
    if span is None:
        return StreamingResponse(_chunks(file.path, 0, size), media_type=kind, headers={**headers, "Content-Length": str(size)})
    first, last = span
    return StreamingResponse(
        _chunks(file.path, first, last - first + 1), status_code=206, media_type=kind,
        headers={**headers, "Content-Length": str(last - first + 1), "Content-Range": f"bytes {first}-{last}/{size}"},
    )
