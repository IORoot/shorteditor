from __future__ import annotations

import json

import pytest

from collector_server.production.path_rewrite import NOT_PATH_COLUMNS, PATH_COLUMNS, rewrite_path, rewrite_stored_paths
from collector_server.production.schema import ensure_schema


def test_a_path_under_the_old_root_moves_to_the_new_root():
    assert rewrite_path("/Volumes/clips/class-1/a.mp4", "/Volumes/clips", "/Volumes/work") == "/Volumes/work/class-1/a.mp4"


def test_the_old_root_itself_maps_to_the_new_root():
    assert rewrite_path("/Volumes/clips", "/Volumes/clips", "/Volumes/work") == "/Volumes/work"


def test_a_path_outside_the_old_root_is_left_alone():
    assert rewrite_path("/Volumes/other/a.mp4", "/Volumes/clips", "/Volumes/work") == "/Volumes/other/a.mp4"


def test_a_folder_that_only_starts_with_the_old_root_name_is_not_rewritten():
    assert rewrite_path("/Volumes/clips2/a.mp4", "/Volumes/clips", "/Volumes/work") == "/Volumes/clips2/a.mp4"
    assert rewrite_path("/Volumes/clips2", "/Volumes/clips", "/Volumes/work") == "/Volumes/clips2"


def test_trailing_slashes_on_the_roots_do_not_change_the_result():
    assert rewrite_path("/Volumes/clips/a.mp4", "/Volumes/clips/", "/Volumes/work/") == "/Volumes/work/a.mp4"


def test_the_longest_matching_old_root_wins_when_roots_are_nested():
    moves = [("/Volumes/clips", "/Volumes/work"), ("/Volumes/clips/out", "/Volumes/done")]
    assert rewrite_stored_paths_value("/Volumes/clips/out/v.mp4", moves) == "/Volumes/done/v.mp4"


def rewrite_stored_paths_value(path, moves):
    from collector_server.production.path_rewrite import rewrite_by_moves

    return rewrite_by_moves(path, moves)


def test_every_column_in_the_real_schema_is_classified_as_a_path_or_not_a_path(db):
    ensure_schema(db)
    classified = set(PATH_COLUMNS) | set(NOT_PATH_COLUMNS)
    uncovered = []
    for table in [row["name"] for row in db.query("SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'production_%'")]:
        for row in db.query(f"PRAGMA table_info({table})"):
            if f"{table}.{row['name']}" not in classified:
                uncovered.append(f"{table}.{row['name']}")
    assert not uncovered, f"columns with no path decision: {uncovered}"


def test_every_path_column_named_in_the_rewrite_exists_in_the_schema(db):
    ensure_schema(db)
    for key in list(PATH_COLUMNS) + list(NOT_PATH_COLUMNS):
        table, column = key.split(".")
        names = {row["name"] for row in db.query(f"PRAGMA table_info({table})")}
        assert column in names, f"{key} is named but not in the schema"


def _clip(path):
    return {"path": path, "duration": 1.0, "size_bytes": 10, "attempts": 1, "kind": "video", "nas_path": None}


def _seed(db):
    """One row in each table that holds a path, at the old roots, plus one path outside the old roots that must not move."""
    old_in, old_out = "/Volumes/clips", "/Volumes/out"
    new_in, new_out = "/Volumes/work", "/Volumes/done"
    db.execute(
        "INSERT INTO production_batches (id, name, input_folder, steps, output_root, created_at, watch_waiting) VALUES (1, 'Coach', ?, '[]', ?, 'now', ?)",
        (f"{old_in}/coach", f"{old_out}/coach", json.dumps([f"{old_in}/coach/new-1"])),
    )
    stages = [{"key": "render", "title": "Render", "status": "done", "started_at": "t", "details": {"seen": f"{old_in}/coach/c1/a.mp4"}, "video": _clip(f"{old_out}/coach/c1.mp4"), "output": None}]
    db.execute(
        "INSERT INTO production_cards (id, batch_id, run_id, folder, number, status, stage_index, stage_key, blocked_items, overrides, output, stages, created_at) VALUES (1, 1, NULL, ?, 1, 'review', 0, '', ?, '{}', ?, ?, 'now')",
        (f"{old_in}/coach/c1", json.dumps([f"{old_in}/coach/c1/b.mp4"]), json.dumps(_clip(f"{old_out}/coach/c1.mp4")), json.dumps(stages)),
    )
    db.execute("INSERT INTO production_batch_seen (batch_id, folder, seen_at) VALUES (1, ?, 'now')", (f"{old_in}/coach/c2",))
    db.execute(
        "INSERT INTO production_exports (id, card_id, batch_id, source_folder, sha256, status, folder, caption, message, created_at, updated_at, trims) VALUES (1, 1, 1, ?, 'x', 'queued', 'folder-id', '', '', 'now', 'now', ?)",
        (f"{old_in}/coach", json.dumps({f"{old_in}/coach/c1/a.mp4": {"start": 0}})),
    )
    db.execute("INSERT INTO production_cleanups (id, disk, root, path) VALUES (1, 'local', ?, ?)", (old_out, f"{old_out}/coach/c1-part"))
    db.execute("INSERT INTO production_watches (id, name, parent_folder, pattern, steps, output_root, created_at, waiting) VALUES (1, 'w', ?, '*', '[]', ?, 'now', ?)", (old_in, old_out, json.dumps([f"{old_in}/new-w"])))
    db.execute("INSERT INTO production_watch_seen (watch_id, folder_path, seen_at) VALUES (1, ?, 'now')", (f"{old_in}/seen-w",))
    db.execute("INSERT INTO production_batch_seen (batch_id, folder, seen_at) VALUES (1, '/Volumes/clips2/x', 'now')")
    return old_in, old_out, new_in, new_out


def test_a_move_rewrites_the_stored_path_in_every_table_that_holds_one(db):
    ensure_schema(db)
    _seed(db)
    rewrite_stored_paths(db, [("/Volumes/clips", "/Volumes/work"), ("/Volumes/out", "/Volumes/done")])

    batch = db.query("SELECT input_folder, output_root, watch_waiting FROM production_batches WHERE id = 1")[0]
    assert batch["input_folder"] == "/Volumes/work/coach"
    assert batch["output_root"] == "/Volumes/done/coach"
    assert json.loads(batch["watch_waiting"]) == ["/Volumes/work/coach/new-1"]

    card = db.query("SELECT folder, blocked_items, output, stages FROM production_cards WHERE id = 1")[0]
    assert card["folder"] == "/Volumes/work/coach/c1"
    assert json.loads(card["blocked_items"]) == ["/Volumes/work/coach/c1/b.mp4"]
    assert json.loads(card["output"])["path"] == "/Volumes/done/coach/c1.mp4"
    stage = json.loads(card["stages"])[0]
    assert stage["video"]["path"] == "/Volumes/done/coach/c1.mp4"
    assert stage["details"]["seen"] == "/Volumes/work/coach/c1/a.mp4"

    assert db.query("SELECT folder FROM production_batch_seen WHERE batch_id = 1 AND folder = '/Volumes/work/coach/c2'")
    assert db.query("SELECT folder FROM production_batch_seen WHERE folder = '/Volumes/clips2/x'")

    export = db.query("SELECT source_folder, trims FROM production_exports WHERE id = 1")[0]
    assert export["source_folder"] == "/Volumes/work/coach"
    assert list(json.loads(export["trims"]))[0] == "/Volumes/work/coach/c1/a.mp4"

    assert db.query("SELECT path FROM production_cleanups WHERE id = 1")[0]["path"] == "/Volumes/done/coach/c1-part"

    watch = db.query("SELECT parent_folder, output_root, waiting FROM production_watches WHERE id = 1")[0]
    assert watch["parent_folder"] == "/Volumes/work"
    assert watch["output_root"] == "/Volumes/done"
    assert json.loads(watch["waiting"]) == ["/Volumes/work/new-w"]
    assert db.query("SELECT folder_path FROM production_watch_seen WHERE watch_id = 1")[0]["folder_path"] == "/Volumes/work/seen-w"
