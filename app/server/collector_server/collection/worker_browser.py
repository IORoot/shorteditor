from __future__ import annotations

import posixpath
from collections.abc import Callable

from collector_server.shared.errors import InvalidInputError
from collector_server.shared.worker import HOST_KEY_CHANGED, KEY_REFUSED, Worker, WorkerUnreachable
from collector_server.shared.worker_listing import list_folder

from .models import BrowseEntry, BrowseResult

WORKER_ROOT = "/"  # where a worker's browser starts when no folder is given

# What the user reads when the worker cannot be used. Any other reason is plain "unreachable".
UNREACHABLE_MESSAGES = {
    KEY_REFUSED: "worker refused the SSH key",
    HOST_KEY_CHANGED: "worker host key is not trusted",
}
DEFAULT_UNREACHABLE_MESSAGE = "worker unreachable"


class WorkerUnavailable(Exception):
    """The worker could not be reached. The message is the one to show."""


def unreachable_message(reason: str) -> str:
    return UNREACHABLE_MESSAGES.get(reason, DEFAULT_UNREACHABLE_MESSAGE)


class WorkerFolderBrowser:
    """Lists a worker's folders, in the same shape as the local folder browser, through the worker's SSH connection."""

    def __init__(self, worker_for: Callable[[str], Worker]) -> None:
        self._worker_for = worker_for  # raises NotFoundError for an id that is not a worker

    def list(self, worker_id: str, path: str | None) -> BrowseResult:
        """Folders directly inside path on the worker. Raises InvalidInputError for a relative path, WorkerUnavailable
        when the worker cannot be reached, and WorkerFolderMissing when the path cannot be read there."""
        target = posixpath.normpath(path) if path else WORKER_ROOT
        if not posixpath.isabs(target):
            raise InvalidInputError("Path must be absolute")
        worker = self._worker_for(worker_id)
        try:
            listing = list_folder(worker, target)
        except WorkerUnreachable as error:
            raise WorkerUnavailable(unreachable_message(error.reason)) from error
        entries = [BrowseEntry(name=name, path=posixpath.join(target, name)) for name in listing.folders if not name.startswith(".")]
        entries.sort(key=lambda entry: entry.name.lower())
        parent = posixpath.dirname(target)
        return BrowseResult(path=target, parent=parent if parent != target else None, entries=entries)
