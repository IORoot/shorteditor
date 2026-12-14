from __future__ import annotations

import os
import posixpath
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from collector_server.shared.camel_model import CamelModel

from collector_server.shared.ffmpeg import FfmpegError
from collector_server.shared.worker import Worker
from collector_server.shared.worker_listing import WorkerFolderMissing, list_folder
from ..pieces import Piece, PiecesData
from ..stage_api import StageContext, StageError


class ScanSettings(CamelModel):
    include_subfolders: bool = Field(True, title="Include subfolders", description="Also look inside the folders within the input folder.")
    extensions: list[Annotated[str, StringConstraints(pattern=r"^\.?[A-Za-z0-9]{1,10}$")]] = Field(["mp4", "mov"], max_length=20, title="File types", description="Video file endings to look for, such as mp4 or mov.")
    max_files: int = Field(5000, ge=1, le=100_000, title="Most files to look at", description="The scan stops with a message if the folder holds more files than this.")
    min_length: float = Field(1.0, ge=0, allow_inf_nan=False, title="Shortest clip (seconds)", description="Clips shorter than this are skipped.")
    name_contains: str = Field("", max_length=100, title="File name contains", description="Only clips whose name includes this text. Leave empty to keep every name.")
    name_mode: Literal["contains", "not_contains"] = Field("contains", title="File name rule", description="Keep the clips whose name matches the text, or the ones whose name does not.")
    skip_hidden_and_duplicates: bool = Field(True, title="Skip hidden and repeated names", description="Leaves out hidden files and a second clip with a name already used.")
    # set on a card by Repost, never in the pipeline's own settings: the one video of the card's folder to use. Empty keeps every video.
    source: str = Field("", max_length=260, json_schema_extra={"hidden": True}, title="Source video", description="The one video of the folder to use. Empty uses every video.")


def describe_folder(folder: str) -> str:
    """What this process can see at the folder, in words, so an empty scan can be explained from the log."""
    volume = folder
    while volume != os.sep and not os.path.ismount(volume):
        volume = os.path.dirname(volume)
    try:
        names = os.listdir(folder)
        listing = f"{len(names)} entries at the top level ({', '.join(sorted(names)[:5]) or 'none'})"
    except OSError as error:
        listing = f"cannot be listed: {error.strerror or error}"
    return f"Looking in {folder}: it {'exists' if os.path.isdir(folder) else 'does not exist'}, {listing}. Volume: {volume}, mounted: {os.path.ismount(volume)}, user {os.getuid()}"


class ScanFolder:
    key = "scan_folder"
    title = "Scan folder"
    description = "Finds every video in the input folder, including its subfolders."
    settings_model = ScanSettings
    transitions = {"none": "pieces"}
    position = "first"

    def run(self, data: None, settings: ScanSettings, ctx: StageContext) -> PiecesData:
        folder = ctx.input_folder
        worker = ctx.scan_worker  # a batch tied to a worker reads its folders there, and probes its clips with that worker's ffprobe
        if worker is None and not os.path.isdir(folder):
            raise StageError(f"The folder {folder} does not exist")
        wanted = {"." + ext.lower().lstrip(".") for ext in settings.extensions}
        items: list[Piece] = []
        too_short: list[str] = []
        seen: set[str] = set()
        duplicates = 0
        if worker is None:
            ctx.log(describe_folder(folder))
            files = self._files(folder, settings.include_subfolders, settings.max_files, ctx.log, settings.skip_hidden_and_duplicates)
        else:
            files = self._worker_files(worker, folder, settings.include_subfolders, settings.max_files, ctx.log, settings.skip_hidden_and_duplicates)
        probe = ctx.ffmpeg if worker is not None else (ctx.local_ffmpeg or ctx.ffmpeg)
        ctx.log(f"Found {len(files)} file{'s' if len(files) != 1 else ''} in the folder and its subfolders")
        for path in files:
            name = os.path.basename(path)
            if os.path.splitext(path)[1].lower() not in wanted:
                continue
            if settings.source:  # a chosen source is the one video, whatever its name
                if name != settings.source:
                    continue
            elif not self._name_matches(name, settings):
                continue
            if settings.skip_hidden_and_duplicates:
                if name.lower() in seen:
                    duplicates += 1
                    continue
                seen.add(name.lower())
            try:
                duration = probe.duration(path)
            except FfmpegError as error:
                if error.code == 127:
                    raise StageError("FFmpeg is not installed") from error
                reason = error.tail[-1] if error.tail else str(error)
                ctx.log(f"Skipped {os.path.basename(path)}: it could not be read ({reason})")
                continue
            if duration <= 0 or duration < settings.min_length:
                too_short.append(os.path.basename(path))
                continue
            items.append(Piece(clip=path, clip_duration=duration, fps=self._frame_rate(probe, path)))
        if duplicates:
            ctx.log(f"Skipped {duplicates} clip{'s' if duplicates != 1 else ''} with a name already used")
        if too_short:
            shown = ", ".join(too_short[:5]) + (f" and {len(too_short) - 5} more" if len(too_short) > 5 else "")
            ctx.log(f"Skipped {len(too_short)} clip{'s' if len(too_short) != 1 else ''} shorter than {settings.min_length:g} s: {shown}")
        if not items:
            raise StageError(f"No clips found in {folder}")
        ctx.log(f"Found {len(items)} clips")
        return PiecesData(items=items)

    @staticmethod
    def _frame_rate(probe, path: str) -> float | None:  # noqa: ANN001 - an FfmpegRunner
        """The clip's frame rate, or None when it cannot be read. The clip is still kept: its handles just do not snap."""
        try:
            return probe.video_info(path)["fps"]
        except FfmpegError:
            return None

    @staticmethod
    def _name_matches(name: str, settings: ScanSettings) -> bool:
        if not settings.name_contains:
            return True
        found = settings.name_contains.lower() in name.lower()
        return found if settings.name_mode == "contains" else not found

    @staticmethod
    def source_names(folder: str, settings: ScanSettings) -> list[str]:
        """The names of the videos the scan would look at in the folder, one per name. A card's source is one of these."""
        wanted = {"." + ext.lower().lstrip(".") for ext in settings.extensions}
        files = ScanFolder._files(folder, settings.include_subfolders, settings.max_files, lambda _: None, settings.skip_hidden_and_duplicates)
        return sorted({os.path.basename(path) for path in files if os.path.splitext(path)[1].lower() in wanted})

    @staticmethod
    def _worker_files(worker: Worker, folder: str, recursive: bool, limit: int, log, skip_hidden: bool) -> list[str]:  # noqa: ANN001
        """Like _files, but the folder is on the worker. An unreachable worker raises WorkerUnreachable, so the card waits for it."""
        found: list[str] = []
        pending = [folder]
        while pending:
            path = pending.pop(0)
            try:
                listing = list_folder(worker, path)
            except WorkerFolderMissing as error:
                if path == folder:
                    raise StageError(f"The folder {folder} does not exist on the worker") from error
                log(f"Skipped folder {path}: it could not be read")
                continue
            found += [posixpath.join(path, f.name) for f in listing.files if not (skip_hidden and f.name.startswith("."))]
            if len(found) > limit:
                raise StageError(f"The folder holds more than {limit} files. Pick a smaller folder")
            if recursive:
                pending += [posixpath.join(path, name) for name in listing.folders if not (skip_hidden and name.startswith("."))]
        return sorted(found)

    @staticmethod
    def _files(folder: str, recursive: bool, limit: int, log, skip_hidden: bool) -> list[str]:
        found: list[str] = []
        # shortcut: symlinked folders are not followed, symlinked files are; revisit if a library uses links
        for root, dirs, files in os.walk(folder, onerror=lambda e: log(f"Skipped folder {e.filename}: {e.strerror}")):
            if skip_hidden:
                dirs[:] = [d for d in dirs if not d.startswith(".")]
            found += [os.path.join(root, name) for name in files if not (skip_hidden and name.startswith("."))]
            if len(found) > limit:
                raise StageError(f"The folder holds more than {limit} files. Pick a smaller folder")
            if not recursive:
                break
        return sorted(os.path.abspath(path) for path in found)


STAGE = ScanFolder()
