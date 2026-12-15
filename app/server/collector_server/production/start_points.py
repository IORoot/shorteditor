"""Where a card can start a run, and why a stage has changed since it last ran. Used by the card's stage list and by the runs themselves."""

from __future__ import annotations

import functools
import hashlib
import itertools
import json
import os
from collections.abc import Iterator
from typing import NamedTuple

from collector_server.shared.worker_files import LOCAL_FILES, Files

from .catalog import StageLibrary
from .models import StageRun
from .pieces import PiecesData, VideoData
from .stage_api import StageError, StageStep
from .stages import cut_versions
from .validation import build_settings

# settings for one run only: left out of the fingerprint, so a send again or a picked version does not count as a change
ONE_RUN = ("resend", "use_stored_once", "picks", "caption_override", "choice")


class StartPoints(NamedTuple):
    allowed: list[bool]  # per enabled stage: can a run start here
    reasons: list[str | None]  # per stage: why it can't, or None when it can
    changed: list[bool]  # per stage: its settings or cut-point choice no longer match the last run
    from_source: list[bool]  # per stage: the stage before it kept files that are gone, so a run from here renders again from the source clips


def fingerprint(settings: dict, choices: dict) -> str:
    """What a stage ran with: its settings without the one-run fields, and the cut-point version each clip used."""
    payload = {"settings": {name: value for name, value in settings.items() if name not in ONE_RUN}, "choices": choices}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def known_fingerprints(settings: dict, defaults: dict, choices: dict) -> Iterator[str]:
    """Every fingerprint this run could have been saved with. A setting added after a run, left at its default, was not in that run's
    fingerprint, so each subset of the default-valued settings is left out in turn. A run that changed a setting still does not match."""
    at_default = [name for name in settings if name in defaults and defaults[name] == settings[name]]
    for count in range(len(at_default) + 1):  # nothing left out first: the usual match
        for left_out in itertools.combinations(at_default, count):
            yield fingerprint({name: value for name, value in settings.items() if name not in left_out}, choices)


def ran_with(saved: str, settings: dict, defaults: dict, choices: dict) -> bool:
    """Was a run saved with this fingerprint one with these settings and choices? The answer is remembered: the board asks for every
    card every couple of seconds, and there are two combinations to try for each setting left at its default."""
    return _ran_with(saved, *(json.dumps(part, default=str) for part in (settings, defaults, choices)))


@functools.lru_cache(maxsize=8192)
def _ran_with(saved: str, settings: str, defaults: str, choices: str) -> bool:
    return saved in known_fingerprints(json.loads(settings), json.loads(defaults), json.loads(choices))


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


def output_problem(row: StageRun, disk: Files | _AssumePresent = LOCAL_FILES) -> str | None:
    """Why a stage's saved output cannot feed the next stage, or None when it can. `disk` is where the batch's files are."""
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
        # a row from before fingerprints were kept has nothing to match; a run from before a setting existed matches without it
        changed[index] = row.fingerprint is None or not ran_with(row.fingerprint, values, defaults_of(library.registry.get(step.key)), choices)
    reasons: list[str | None] = []
    from_source: list[bool] = []
    for index in range(len(active)):
        reason, gone = _refusal(status, index, stages, active, titles, changed, disk)
        reasons.append(reason)
        from_source.append(gone)
    # a stage whose kept files are gone can start: it renders again from the source clips, so it is allowed, with its reason kept
    return StartPoints([reason is None or gone for reason, gone in zip(reasons, from_source)], reasons, changed, from_source)


def _refusal(status: str, index: int, stages: list[StageRun], active: list[StageStep], titles: list[str], changed: list[bool], disk: Files | _AssumePresent) -> tuple[str | None, bool]:
    """Why a stage cannot start a run, or None, with whether that reason is only the stage's kept files being gone."""
    if status in ("queued", "running"):
        return f"A {status} card cannot run from a stage", False
    if index == 0:
        return None, False  # the first stage is always a start point
    if len(stages) <= index:
        return f"The last run did not reach {titles[index]}", False
    if [row.key for row in stages[:index + 1]] != [step.key for step in active[:index + 1]]:
        return "The pipeline changed since the earlier stages ran. Run the whole card again", False
    for earlier in range(index):
        if stages[earlier].status != "done":
            return f"{titles[earlier]} did not finish in the last run", False
    problem = output_problem(stages[index - 1], disk)
    if problem:
        return problem, output_files_gone(stages[index - 1], disk)
    for earlier in range(index):
        if changed[earlier]:
            return f"{titles[earlier]} changed since the last run", False
    return None, False
