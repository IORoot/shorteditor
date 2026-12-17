from __future__ import annotations

import os

from .models import BrowseEntry, BrowseMode, BrowseResult

VIDEO_SUFFIXES = (".mp4", ".mov")  # the videos the test modal can pick, matched without regard to case


class FolderBrowser:
    def __init__(self, default: str | None = None) -> None:
        self._default = default

    def list(self, path: str | None, mode: BrowseMode = "folders") -> BrowseResult:
        """The folders in path. In the videos mode, also the .mp4 and .mov files in it, after the folders."""
        target = self._resolve(path)
        if not os.path.isdir(target):
            raise FileNotFoundError(f"Folder not found: {target}")
        folders: list[BrowseEntry] = []
        files: list[BrowseEntry] = []
        with os.scandir(target) as scan:
            for entry in scan:
                if entry.name.startswith("."):
                    continue
                if entry.is_dir():
                    folders.append(BrowseEntry(name=entry.name, path=entry.path))
                elif mode == "videos" and entry.is_file() and entry.name.lower().endswith(VIDEO_SUFFIXES):
                    files.append(BrowseEntry(name=entry.name, path=entry.path, is_file=True))
        folders.sort(key=lambda item: item.name.lower())
        files.sort(key=lambda item: item.name.lower())
        entries = folders + files
        parent = os.path.dirname(target)
        return BrowseResult(path=target, parent=parent if parent != target else None, entries=entries)

    def root(self) -> str:
        """The folder the picker opens on when it is given no path."""
        return self._resolve(None)

    def _resolve(self, path: str | None) -> str:
        if path:
            expanded = os.path.expanduser(path)
            if not os.path.isabs(expanded):
                raise ValueError("Path must be absolute")
            return os.path.normpath(expanded)
        if self._default:
            return self._default
        return "/Volumes" if os.path.isdir("/Volumes") else os.path.expanduser("~")
