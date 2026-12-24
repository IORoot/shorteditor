import hashlib
import json
import time

import pytest

from collector_server.production import start_points as start_points_module
from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.models import StageRun
from collector_server.production.stage_api import StageStep
from collector_server.production.start_points import start_points

LIBRARY = StageLibrary(build_registry())
NOW = "2026-11-22T10:00:00+00:00"
OLD_ONE_RUN = ("resend", "use_stored_once", "picks", "caption_override", "choice")  # what fingerprints left out before each row kept its setting names


def dumped(key, values):
    return LIBRARY.registry.get(key).settings_model(**values).model_dump(mode="json", by_alias=True)


def old_row(key, values=None, without=(), details=None):
    """A row as it was saved before rows kept their setting names, by a version that did not have the `without` settings yet."""
    settings = {name: value for name, value in dumped(key, values or {}).items() if name not in (*OLD_ONE_RUN, *without)}
    digest = hashlib.sha256(json.dumps({"settings": settings, "choices": {}}, sort_keys=True).encode()).hexdigest()
    return StageRun(key=key, title=key, status="done", started_at=NOW, fingerprint=digest, details=details)


def new_row(key, values=None):
    return StageRun(key=key, title=key, status="done", started_at=NOW, **start_points_module.saved_fingerprint(key, dumped(key, values or {}), {}))


def changed(row, values=None):
    return start_points("approved", 1, {}, [row], [StageStep(key=row.key, settings=values or {})], LIBRARY, "").changed[0]


@pytest.mark.parametrize("key", [stage.key for stage in LIBRARY.registry.all()])
def test_an_unchanged_old_row_still_matches_for_every_stage(key):
    assert not changed(old_row(key))


@pytest.mark.parametrize("key, without", [
    ("order_clips", ["limit"]),
    ("join_pieces", ["barColor"]),
    ("limit_length", ["minRemainderSeconds"]),
    ("scan_folder", ["source"]),
    ("postiz_export", ["partGapMinutes", "overflowCaption", "overflowApproval"]),
    ("detect_action", ["noSectionsRetryPrompt"]),
    ("detect_action", ["noSectionsRetryPrompt", "sendMode", "proxyHeight", "proxyCrf", "proxyFps", "chunkSeconds", "chunkOverlap"]),
])
def test_an_old_row_from_before_a_setting_existed_matches_while_that_setting_is_at_its_default(key, without):
    assert not changed(old_row(key, without=without))


def test_an_old_row_from_before_a_setting_existed_reads_as_changed_once_that_setting_is_changed():
    assert changed(old_row("order_clips", without=["limit"]), {"limit": 3})
    assert changed(old_row("order_clips", without=["limit"]), {"seed": 3})


def test_an_old_row_that_used_a_stored_version_once_matches():
    assert not changed(old_row("detect_action", {"use_stored_once": True}))


def test_an_old_limit_length_row_is_compared_by_the_choice_in_its_details():
    row = old_row("limit_length", {"choice": "split"}, details={"choice": "split"})
    assert not changed(row, {"choice": "split"})
    assert changed(row, {"choice": "keep_first"})
    assert not changed(old_row("limit_length", {"choice": "split"}), {"choice": "split"})  # its details could not be read


def test_an_old_post_iz_row_ignores_a_caption_edited_since():
    assert not changed(old_row("postiz_export"), {"caption_override": "Mine"})
    assert not changed(old_row("postiz_export", {"caption_override": "Mine"}), {"caption_override": "Mine"})


@pytest.mark.parametrize("make", [old_row, new_row])
@pytest.mark.parametrize("key, once", [
    ("detect_action", {"use_stored_once": True, "resend": ["*"]}),
    ("postiz_export", {"choice": "Post it"}),
    ("review_by_hand", {"picks": [0]}),
])
def test_one_run_settings_do_not_read_as_a_change(make, key, once):
    assert not changed(make(key, once))
    assert not changed(make(key), once)


def test_a_new_row_matches_its_own_settings_and_reads_as_changed_with_others():
    row = new_row("limit_length", {"choice": "split"})
    assert not changed(row, {"choice": "split"})
    assert changed(row, {"choice": "keep_first"})
    assert changed(row)


@pytest.mark.parametrize("make", [old_row, new_row])
def test_a_setting_added_later_counts_only_once_it_leaves_its_default(make, monkeypatch):
    row = make("order_clips")
    stage = LIBRARY.registry.get("order_clips")

    class Later(stage.settings_model):
        added_later: int = 5

    monkeypatch.setattr(stage, "settings_model", Later, raising=False)
    assert not changed(row)
    assert changed(row, {"added_later": 6})


@pytest.mark.parametrize("make", [old_row, new_row])
def test_a_non_match_on_detect_actions_defaults_is_quick(make):
    row = make("detect_action", {"merge_gap": 7})
    began = time.perf_counter()
    assert changed(row)
    assert time.perf_counter() - began < 0.1


def test_the_board_does_not_redo_the_work_for_an_old_row_on_every_refresh(monkeypatch):
    row = old_row("detect_action", {"merge_gap": 8})
    assert changed(row)
    calls = []
    monkeypatch.setattr(start_points_module, "fingerprint", lambda *args: calls.append(1))
    assert changed(row)
    assert calls == []
