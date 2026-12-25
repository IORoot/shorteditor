"""Where a card can start a run, and why a stage has changed since it last ran. Used by the card's stage list and by the runs themselves."""

from __future__ import annotations

import functools
import hashlib
import itertools
import json
import os
from collections.abc import Collection
from typing import NamedTuple

from collector_server.shared.worker_files import LOCAL_FILES, Files

from .catalog import StageLibrary
from .models import StageRun
from .pieces import PiecesData, VideoData
from .stage_api import StageError, StageStep
from .stages import cut_versions
from .validation import build_settings

# settings for one run only: left out of the fingerprint, so a send again or a picked version does not count as a change
ONE_RUN = {"detect_action": ("resend", "useStoredOnce"), "review_by_hand": ("picks",), "postiz_export": ("choice", "captionOverride")}

# Rows saved before each row kept its setting names: the settings such a row always has, and those added while rows like it were being
# saved, which it may lack. Frozen: a setting added from now on is in no old row, so it does not belong here.
_OLD_ROWS = {
    "scan_folder": ("includeSubfolders extensions maxFiles minLength nameContains nameMode skipHiddenAndDuplicates", "source"),
    "order_clips": ("orderBy direction seed fallback", "limit"),
    "detect_action": ("prompt variables retryPrompt outputLimitRetryPrompt invalidTimestampPrompt framesPerSecond paddingBefore paddingAfter mergeGap minAction cutPoints",
                      "noSectionsRetryPrompt sendMode proxyHeight proxyCrf proxyFps chunkSeconds chunkOverlap"),
    "limit_length": ("maxSeconds trimFrom", "minRemainderSeconds"),
    "apply_trims": ("trims", ""),
    "join_pieces": ("width height fps fit loudness", "barColor"),
    "render_output": ("preset quality fps audioKbps maxSizeMb fileName", ""),
    "ffmpeg": ("runOn options", ""),
    "postiz_export": ("mode folderId pipelineId channels caption sourcePattern approval postType", "partGapMinutes overflowCaption overflowApproval"),
}


class StartPoints(NamedTuple):
    allowed: list[bool]  # per enabled stage: can a run start here
    reasons: list[str | None]  # per stage: why it can't, or None when it can
    changed: list[bool]  # per stage: its settings or cut-point choice no longer match the last run


def fingerprint(settings: dict, choices: dict) -> str:
    """What a stage ran with: its settings, and the cut-point version each clip used."""
    return hashlib.sha256(json.dumps({"settings": settings, "choices": choices}, sort_keys=True, default=str).encode()).hexdigest()


def _lasting(key: str, settings: dict) -> dict:
    """A stage's settings without the ones for one run only."""
    return {name: value for name, value in settings.items() if name not in ONE_RUN.get(key, ())}


def saved_fingerprint(key: str, settings: dict, choices: dict) -> dict:
    """What a finished stage's row keeps to tell later whether the stage has changed."""
    lasting = _lasting(key, settings)
    return {"fingerprint": fingerprint(lasting, choices), "fingerprint_names": sorted(lasting)}


def _matches(saved: str, names: Collection[str], settings: dict, defaults: dict, choices: dict) -> bool:
    """Was this fingerprint made from these settings, by a version that had only the named ones? The others must be at their defaults."""
    if any(name not in defaults or defaults[name] != value for name, value in settings.items() if name not in names):
        return False
    return fingerprint({name: value for name, value in settings.items() if name in names}, choices) == saved


def ran_with(row: StageRun, settings: dict, defaults: dict, choices: dict) -> bool:
    """Did this row's run use these settings and choices?"""
    if row.fingerprint is None:
        return False  # a row from before fingerprints were kept has nothing to match
    if row.fingerprint_names is not None:
        return _matches(row.fingerprint, row.fingerprint_names, _lasting(row.key, settings), defaults, choices)
    if row.key == "limit_length" and (row.details or {}).get("choice", settings["choice"]) != settings["choice"]:
        return False  # an old fingerprint left the choice out, but the row's details have it
    return _old_row_ran_with(row.key, row.fingerprint, *(json.dumps(part, default=str) for part in (settings, defaults, choices)))


@functools.lru_cache(maxsize=8192)  # the board asks for every card every couple of seconds
def _old_row_ran_with(key: str, saved: str, settings_json: str, defaults_json: str, choices_json: str) -> bool:
    """`ran_with` for a row without its setting names: tries each set of names, and each one-run value, it could have been saved with."""
    settings, defaults, choices = json.loads(settings_json), json.loads(defaults_json), json.loads(choices_json)
    lasting = _lasting(key, settings)
    if key == "limit_length":
        del lasting["choice"]
    always, added = (names.split() for names in _OLD_ROWS.get(key, (" ".join(lasting), "")))
    # old fingerprints kept these two one-run settings by mistake
    once = {"detect_action": [{"useStoredOnce": False}, {"useStoredOnce": True}],
            "postiz_export": [{"captionOverride": None}, {"captionOverride": settings.get("captionOverride")}]}.get(key, [{}])
    return any(
        _matches(saved, {*always, *some, *extra}, {**lasting, **extra}, defaults, choices)
        for count in range(len(added), -1, -1)  # nothing missing first: the usual match
        for some in itertools.combinations(added, count)
        for extra in once
    )


def defaults_of(stage) -> dict:  # noqa: ANN001
    """The settings a stage uses when nothing is set, as the fingerprint keeps them; empty when the stage has required settings."""
    try:
        return stage.settings_model().model_dump(mode="json", by_alias=True)
    except Exception:  # a required setting has no default to compare with
        return {}


def recorded_choices(details: dict | None) -> dict[str, int]:
    """The cut-point version each clip used in a stage's last run (Detect action keeps these in its details)."""
    rows = (details or {}).get("versions") or []
    return {row["clipKey"]: row["version"] for row in rows if row.get("clipKey") and row.get("version") is not None}


def current_choices(root: str, card_id: int, recorded: dict) -> dict[str, int]:
    """The cut-point version each of those clips uses now: the one the card chose, or the newest one."""
    now = {}
    for key in recorded:
        chosen = cut_versions.selected(root, key, card_id)
        if chosen is None:
            stored = cut_versions.list_versions(root, key)
            chosen = stored[-1]["number"] if stored else None
        now[key] = chosen
    return now


def settings_dict(stage, step: StageStep, overrides: dict) -> dict | None:  # noqa: ANN001
    """The merged settings a stage runs with, or None when they are not valid."""
    try:
        return build_settings(stage, {**step.settings, **overrides.get(step.key, {})}).model_dump(mode="json", by_alias=True)
    except StageError:
        return None


class _AssumePresent:
    """A disk where every file is taken to be there, for the board, which does not call a worker for each card. A run checks the real files."""

    @staticmethod
    def isfile(path: str) -> bool:
        return True


ASSUME_PRESENT = _AssumePresent()


def _output_files(row: StageRun) -> list[str] | None:
    """The files a stage's saved output is made of, or None when the row kept no output at all."""
    output = row.output if row.output is not None else row.video  # a row from before outputs were kept has only its video
    if output is None:
        return None
    return [output.path] if isinstance(output, VideoData) else sorted({piece.clip for piece in output.items})


def output_files_gone(row: StageRun, disk: Files | _AssumePresent = LOCAL_FILES) -> bool:
    """Is a stage's saved output on disk but missing a file? A move leaves stored paths behind without copying every intermediate file."""
    files = _output_files(row)
    return files is not None and not all(disk.isfile(path) for path in files)


def nas_copy_saved(row: StageRun) -> bool:
    """Has this stage's output been copied to the NAS, and is that copy still there? A later stage can post from the copy
    without the worker's result folder, which goes when a card is blocked."""
    output = row.output if row.output is not None else row.video
    return isinstance(output, VideoData) and bool(output.nas_path) and os.path.isfile(output.nas_path)


def output_problem(row: StageRun, disk: Files | _AssumePresent = LOCAL_FILES) -> str | None:
    """Why a stage's saved output cannot feed the next stage, or None when it can. `disk` is where the batch's files are."""
    if nas_copy_saved(row):
        return None
    if _output_files(row) is None:
        return f"The saved output of {row.title} is missing. Run the whole card again"
    if output_files_gone(row, disk):
        return f"A file of {row.title}'s saved output is gone. Run the whole card again"
    return None


def start_points(status: str, card_id: int, overrides: dict, stages: list[StageRun], steps: list[StageStep],
                 library: StageLibrary, cut_root: str, disk: Files | _AssumePresent = LOCAL_FILES) -> StartPoints:
    """Per enabled stage of a card's own copy of its stages: can a run start there, and why not. Uses the card's latest run only."""
    active = [step for step in steps if step.enabled]
    titles = [library.registry.get(step.key).title if library.known(step.key) else step.key for step in active]
    changed = [False] * len(active)
    for index, step in enumerate(active):
        row = stages[index] if index < len(stages) else None
        if row is None or row.status != "done" or not library.known(step.key):
            continue
        values = settings_dict(library.registry.get(step.key), step, overrides)
        if values is None:
            continue
        choices = current_choices(cut_root, card_id, recorded_choices(row.details))
        changed[index] = not ran_with(row, values, defaults_of(library.registry.get(step.key)), choices)
    reasons = [_refusal(status, index, stages, active, titles, changed, disk) for index in range(len(active))]
    return StartPoints([reason is None for reason in reasons], reasons, changed)


def _refusal(status: str, index: int, stages: list[StageRun], active: list[StageStep], titles: list[str], changed: list[bool], disk: Files | _AssumePresent) -> str | None:
    """Why a stage cannot start a run, or None. A stage whose kept files are gone is refused: only the whole card can run from source."""
    if status in ("queued", "running"):
        return f"A {status} card cannot run from a stage"
    if index == 0:
        return None  # the first stage is always a start point
    if len(stages) <= index:
        return f"The last run did not reach {titles[index]}"
    if [row.key for row in stages[:index + 1]] != [step.key for step in active[:index + 1]]:
        return "The pipeline changed since the earlier stages ran. Run the whole card again"
    for earlier in range(index):
        if stages[earlier].status != "done":
            return f"{titles[earlier]} did not finish in the last run"
    problem = output_problem(stages[index - 1], disk)
    if problem:
        return problem
    for earlier in range(index):
        if changed[earlier]:
            return f"{titles[earlier]} changed since the last run"
    return None
