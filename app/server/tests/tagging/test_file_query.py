from __future__ import annotations

import base64
import json
import os
import time

import pytest

from .support import make_client, register

API = "/api/tagging"
FILES = f"{API}/files"
TAGS = f"{API}/tags"
OPTIONS = f"{API}/options"
DEFAULT_PAGE = 200
SORT_CASES = [(sort, direction) for sort in ("name", "dateAdded", "size", "status", "tagCount") for direction in ("asc", "desc")]


# ---- building a varied library, with the expected answers worked out here ---------------------------------------------------------


def make_tags(client) -> dict[str, int]:
    return {name: client.post(TAGS, json={"name": name}).json()["id"] for name in ("balance", "rail", "flip", "wild")}


def stamp_file(db, client, file_id: int, kind: str, *, current: bool) -> None:
    """A tagging stamp that is the one a file of this kind gets now (current) or one from an older model (not current)."""
    options = client.get(OPTIONS).json()
    version = client.get(TAGS).json()["vocabularyVersion"]
    if kind == "video":
        settings = {"kind": "video", "mode": "spread", "frames": options["videoFrameCount"], "maxEdge": options["imageMaxEdge"]}
    else:
        settings = {"kind": "image", "maxEdge": options["imageMaxEdge"]}
    model = "some/model" if current else "old/model"
    db.execute(
        "INSERT INTO tagging_stamps (file_id, engine, model, vocabulary_version, input_settings, tagged_at) VALUES (?, 'openrouter', ?, ?, ?, 't')",
        (file_id, model, version, json.dumps(settings, sort_keys=True)),
    )


def build_varied(db, client, tmp_path):
    """25 files in one folder. Each has a name (some share a basename, one is in a subfolder), a size (some ties), a kind, a status
    (pending, tagged, out of date, or missing), applied tags (0 to 2) and sometimes a queued tag. Returns the tag ids and each file's facts."""
    tags = make_tags(client)
    folder = tmp_path / "library"
    files = []
    for n in range(1, 26):
        base = ["delta", "Alpha", "charlie", "bravo", "echo"][n % 5]
        ext = "mp4" if n % 3 == 0 else "jpg"
        name = f"{'sub/' if n % 7 == 0 else ''}{base}.{ext}"
        kind = "video" if ext == "mp4" else "image"
        category = n % 4  # 0 pending, 1 tagged and current, 2 tagged and out of date, 3 missing
        raw = "tagged" if category in (1, 2) or (category == 3 and n % 2) else "pending"
        missing, stale = category == 3, category == 2
        applied = ["balance", "rail", "flip"][: n % 3]
        review = ["wild"] if n % 5 == 0 else []
        file_id = register(db, folder, name, kind=kind, fingerprint=f"fp-{n}")
        db.execute("UPDATE tagging_files SET size = ?, status = ?, missing = ? WHERE id = ?", (1 + (n * 5) % 3, raw, int(missing), file_id))
        for tag in applied:
            db.execute("INSERT INTO tagging_file_tags (file_id, tag_id, confidence, state) VALUES (?, ?, 0.9, 'applied')", (file_id, tags[tag]))
        for tag in review:
            db.execute("INSERT INTO tagging_file_tags (file_id, tag_id, confidence, state) VALUES (?, ?, 0.4, 'review')", (file_id, tags[tag]))
        if raw == "tagged":
            stamp_file(db, client, file_id, kind, current=not stale)
        files.append({
            "id": file_id, "name": os.path.basename(name), "size": 1 + (n * 5) % 3, "raw": raw, "missing": missing, "stale": stale, "kind": kind,
            "applied": set(applied), "review": set(review), "folder": str(folder),
            "rank": 3 if missing else 2 if stale else 1 if raw == "tagged" else 0,
        })
    return tags, files


SORT_KEYS = {
    "name": lambda f: (f["name"].lower(), f["id"]),
    "dateAdded": lambda f: f["id"],
    "size": lambda f: (f["size"], f["id"]),
    "status": lambda f: (f["rank"], f["id"]),
    "tagCount": lambda f: (len(f["applied"]), f["id"]),
}


def expected(files, sort: str, direction: str) -> list[int]:
    """The ids in the order the sort asks for. A descending sort reverses the tie-breaker too."""
    return [f["id"] for f in sorted(files, key=SORT_KEYS[sort], reverse=direction == "desc")]


def all_pages(client, params: dict, limit: int, cursor: str | None = None) -> list[dict]:
    """Every page from the start (or from the cursor given), following each next cursor until the answer says there are no more."""
    pages = []
    while True:
        query = {**params, "limit": limit, **({"cursor": cursor} if cursor else {})}
        response = client.get(FILES, params=query)
        assert response.status_code == 200, response.text
        page = response.json()
        pages.append(page)
        if not page["hasMore"]:
            assert page["nextCursor"] is None
            return pages
        assert page["nextCursor"], "a page that has more must give a cursor"
        cursor = page["nextCursor"]


def ids_of(pages: list[dict]) -> list[int]:
    return [entry["id"] for page in pages for entry in page["files"]]


# ---- paging ------------------------------------------------------------------------------------------------------------------


def test_a_page_holds_two_hundred_files_by_default_and_carries_no_total(db, tmp_path):
    for n in range(201):
        register(db, tmp_path, f"{n}.jpg", fingerprint=f"fp{n}")
    client = make_client(db)
    first = client.get(FILES).json()
    assert len(first["files"]) == DEFAULT_PAGE and first["hasMore"] is True and isinstance(first["nextCursor"], str)
    assert set(first) == {"files", "hasMore", "nextCursor"}  # no count of the whole library
    last = client.get(FILES, params={"cursor": first["nextCursor"]}).json()
    assert len(last["files"]) == 1 and last["hasMore"] is False and last["nextCursor"] is None


@pytest.mark.parametrize("sort,direction", SORT_CASES)
def test_each_sort_pages_without_duplicates_or_gaps_and_matches_the_order(db, tmp_path, sort, direction):
    client = make_client(db)
    _, files = build_varied(db, client, tmp_path)
    order = expected(files, sort, direction)
    params = {"sort": sort, "direction": direction}
    small = all_pages(client, params, limit=4)
    assert [len(page["files"]) for page in small[:-1]] == [4] * (len(small) - 1)
    assert 0 < len(small[-1]["files"]) <= 4
    assert ids_of(small) == order
    assert ids_of(all_pages(client, params, limit=DEFAULT_PAGE)) == order


def test_a_cursor_still_continues_after_a_file_on_an_earlier_page_is_cleared(db, tmp_path):
    client = make_client(db)
    _, files = build_varied(db, client, tmp_path)
    before = expected(files, "name", "asc")
    first = client.get(FILES, params={"sort": "name", "direction": "asc", "limit": 4}).json()
    earlier = first["files"][0]["id"]
    removed = {f["id"] for f in files if f["missing"]} | {earlier}
    db.execute("UPDATE tagging_files SET missing = 1 WHERE id = ?", (earlier,))  # now missing, so the clear removes it with the others
    assert client.delete(f"{API}/files/missing").json()["removed"] == len(removed)
    rest = all_pages(client, {"sort": "name", "direction": "asc"}, 4, cursor=first["nextCursor"])
    assert ids_of(rest) == [i for i in before[4:] if i not in removed]


@pytest.mark.parametrize("sort,direction", [("name", "asc"), ("name", "desc"), ("dateAdded", "asc"), ("dateAdded", "desc")])
def test_a_cursor_still_continues_after_a_file_on_an_earlier_page_is_changed(db, tmp_path, sort, direction):
    client = make_client(db)
    tags, files = build_varied(db, client, tmp_path)
    order = expected(files, sort, direction)
    first = client.get(FILES, params={"sort": sort, "direction": direction, "limit": 4}).json()
    earlier = first["files"][0]["id"]
    db.execute("UPDATE tagging_files SET status = 'tagged' WHERE id = ?", (earlier,))
    db.execute("INSERT INTO tagging_file_tags (file_id, tag_id, confidence, state) VALUES (?, ?, 0.9, 'applied')", (earlier, tags["flip"]))
    rest = all_pages(client, {"sort": sort, "direction": direction}, 4, cursor=first["nextCursor"])
    assert ids_of(rest) == order[4:]


# ---- filters -----------------------------------------------------------------------------------------------------------------


def test_each_filter_alone_keeps_exactly_the_files_it_names(db, tmp_path):
    client = make_client(db)
    tags, files = build_varied(db, client, tmp_path)
    cases = [
        ({"status": "pending"}, lambda f: f["raw"] == "pending"),
        ({"status": "tagged"}, lambda f: f["raw"] == "tagged"),
        ({"status": "outOfDate"}, lambda f: f["stale"]),
        ({"status": "missing"}, lambda f: f["missing"]),
        ({"stale": "true"}, lambda f: f["stale"]),
        ({"stale": "false"}, lambda f: not f["stale"]),
        ({"missing": "true"}, lambda f: f["missing"]),
        ({"missing": "false"}, lambda f: not f["missing"]),
        ({"kind": "video"}, lambda f: f["kind"] == "video"),
        ({"kind": "image"}, lambda f: f["kind"] == "image"),
        ({"tag": tags["balance"]}, lambda f: "balance" in f["applied"] | f["review"]),
        ({"tag": tags["wild"], "tagState": "review"}, lambda f: "wild" in f["review"]),
        ({"tag": tags["balance"], "tagState": "applied"}, lambda f: "balance" in f["applied"]),
        ({"folderId": 1}, lambda f: True),
    ]
    for params, keep in cases:
        got = ids_of(all_pages(client, params, DEFAULT_PAGE))
        assert got == expected([f for f in files if keep(f)], "dateAdded", "desc"), params


def test_filters_combine(db, tmp_path):
    client = make_client(db)
    tags, files = build_varied(db, client, tmp_path)
    cases = [
        ({"status": "tagged", "kind": "image"}, lambda f: f["raw"] == "tagged" and f["kind"] == "image"),
        ({"status": "outOfDate", "tag": tags["rail"], "tagState": "applied"}, lambda f: f["stale"] and "rail" in f["applied"]),
        ({"kind": "video", "missing": "false"}, lambda f: f["kind"] == "video" and not f["missing"]),
        ({"status": "pending", "stale": "true"}, lambda f: False),
        ({"status": "tagged", "tag": tags["wild"]}, lambda f: f["raw"] == "tagged" and "wild" in f["review"] | f["applied"]),
    ]
    for params, keep in cases:
        got = ids_of(all_pages(client, params, DEFAULT_PAGE))
        assert got == expected([f for f in files if keep(f)], "dateAdded", "desc"), params


def test_the_tag_filter_matches_applied_and_queued_tags_and_the_state_can_be_chosen(db, tmp_path):
    client = make_client(db)
    tags = make_tags(client)
    applied, queued, both, none = (register(db, tmp_path, n, fingerprint=f"fp-{n}") for n in ("a.jpg", "b.jpg", "c.jpg", "d.jpg"))
    db.execute("INSERT INTO tagging_file_tags (file_id, tag_id, confidence, state) VALUES (?, ?, 0.9, 'applied')", (applied, tags["rail"]))
    db.execute("INSERT INTO tagging_file_tags (file_id, tag_id, confidence, state) VALUES (?, ?, 0.4, 'review')", (queued, tags["rail"]))
    db.execute("INSERT INTO tagging_file_tags (file_id, tag_id, confidence, state) VALUES (?, ?, 0.9, 'applied')", (both, tags["rail"]))
    db.execute("INSERT INTO tagging_file_tags (file_id, tag_id, confidence, state) VALUES (?, ?, 0.4, 'review')", (both, tags["wild"]))
    rail = tags["rail"]
    assert ids_of(all_pages(client, {"tag": rail}, DEFAULT_PAGE)) == [both, queued, applied]  # the default is any state
    assert ids_of(all_pages(client, {"tag": rail, "tagState": "any"}, DEFAULT_PAGE)) == [both, queued, applied]
    assert ids_of(all_pages(client, {"tag": rail, "tagState": "applied"}, DEFAULT_PAGE)) == [both, applied]
    assert ids_of(all_pages(client, {"tag": rail, "tagState": "review"}, DEFAULT_PAGE)) == [queued]
    assert none not in ids_of(all_pages(client, {"tag": rail}, DEFAULT_PAGE))


def test_a_subtree_takes_subfolders_by_path_and_respects_the_separator(db, tmp_path):
    client = make_client(db)
    b = tmp_path / "a" / "b"
    in_b = register(db, b, "x.jpg", fingerprint="fx")
    in_b_sub = register(db, b, "sub/y.jpg", fingerprint="fy")  # a file in a subfolder of b, listed under b
    sub = b / "sub"
    in_listed_sub = register(db, sub, "z.jpg", fingerprint="fz")  # the same subfolder, listed on its own
    in_bc = register(db, tmp_path / "a" / "bc", "w.jpg", fingerprint="fw")  # a sibling whose name starts with b
    folders = {f["path"]: f["id"] for f in client.get(f"{API}/folders").json()}
    b_id = folders[str(b)]
    assert ids_of(all_pages(client, {"folderId": b_id, "subtree": "true"}, DEFAULT_PAGE)) == [in_listed_sub, in_b_sub, in_b]
    assert ids_of(all_pages(client, {"folderId": b_id}, DEFAULT_PAGE)) == [in_b_sub, in_b]
    assert ids_of(all_pages(client, {"folderId": b_id, "subtree": "false"}, DEFAULT_PAGE)) == [in_b_sub, in_b]
    assert ids_of(all_pages(client, {"folderId": folders[str(tmp_path / "a" / "bc")], "subtree": "true"}, DEFAULT_PAGE)) == [in_bc]


def test_subtree_without_a_folder_is_refused(db, tmp_path):
    register(db, tmp_path, "a.jpg")
    assert make_client(db).get(FILES, params={"subtree": "true"}).status_code == 400


# ---- sorting -----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("sort,direction", SORT_CASES)
def test_each_sort_orders_both_ways_with_the_file_id_as_the_tie_breaker(db, tmp_path, sort, direction):
    client = make_client(db)
    _, files = build_varied(db, client, tmp_path)
    got = ids_of(all_pages(client, {"sort": sort, "direction": direction}, DEFAULT_PAGE))
    assert got == expected(files, sort, direction)


def test_a_sort_with_no_direction_is_ascending_and_the_default_list_is_newest_first(db, tmp_path):
    client = make_client(db)
    _, files = build_varied(db, client, tmp_path)
    assert ids_of(all_pages(client, {"sort": "size"}, DEFAULT_PAGE)) == expected(files, "size", "asc")
    assert ids_of(all_pages(client, {}, DEFAULT_PAGE)) == expected(files, "dateAdded", "desc")


def test_a_name_sort_ignores_case_and_folders(db, tmp_path):
    client = make_client(db)
    b = register(db, tmp_path, "beta.jpg", fingerprint="fb")
    a_in_sub = register(db, tmp_path, "sub/Alpha.jpg", fingerprint="fa")
    a = register(db, tmp_path, "alpha.jpg", fingerprint="fa2")
    assert ids_of(all_pages(client, {"sort": "name"}, DEFAULT_PAGE)) == [a_in_sub, a, b]


# ---- cursors and invalid options ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "params",
    [
        {"sort": "bogus"},
        {"sort": "name", "direction": "sideways"},
        {"cursor": "not-a-cursor!"},
        {"cursor": base64.urlsafe_b64encode(b"[1, 2]").decode()},
        {"cursor": base64.urlsafe_b64encode(b'{"s": "name"}').decode()},
        {"limit": DEFAULT_PAGE + 1},
        {"limit": 0},
        {"kind": "audio"},
        {"tag": "abc"},
        {"tagState": "maybe"},
        {"status": "bogus"},
        {"subtree": "true"},
        {"before": 3, "sort": "name"},
    ],
)
def test_an_invalid_option_is_refused_and_changes_nothing(db, tmp_path, params):
    client = make_client(db)
    build_varied(db, client, tmp_path)
    before = (db.query("SELECT COUNT(*) AS n FROM tagging_files")[0]["n"], db.query("SELECT COUNT(*) AS n FROM tagging_file_tags")[0]["n"])
    response = client.get(FILES, params=params)
    assert response.status_code in (400, 422), response.text
    assert before == (db.query("SELECT COUNT(*) AS n FROM tagging_files")[0]["n"], db.query("SELECT COUNT(*) AS n FROM tagging_file_tags")[0]["n"])


def test_a_cursor_from_one_sort_is_refused_by_another(db, tmp_path):
    client = make_client(db)
    build_varied(db, client, tmp_path)
    cursor = client.get(FILES, params={"sort": "name", "limit": 4}).json()["nextCursor"]
    assert client.get(FILES, params={"sort": "size", "cursor": cursor}).status_code == 400
    assert client.get(FILES, params={"sort": "name", "direction": "desc", "cursor": cursor}).status_code == 400
    assert client.get(FILES, params={"sort": "name", "cursor": cursor}).status_code == 200


# ---- the first page of a large folder ----------------------------------------------------------------------------------------


def test_the_first_page_of_twenty_thousand_files_is_quick_and_reads_only_a_page(db, tmp_path, monkeypatch, capsys):
    client = make_client(db)
    folder_id = register(db, tmp_path, "seed.png")
    db.execute("DELETE FROM tagging_files")
    total = 20000
    db.executemany(
        "INSERT INTO tagging_files (id, fingerprint, path, folder_id, size, kind, first_seen_at, status, missing) VALUES (?, ?, ?, ?, ?, ?, 't', ?, 0)",
        [(n, f"fp{n}", f"{tmp_path}/f{n}.jpg", folder_id, 1 + n % 5, "image", "tagged" if n % 2 else "pending") for n in range(1, total + 1)],
    )
    read = []
    real_query = db.query

    def spy(sql, params=()):
        rows = real_query(sql, params)
        if "tagging_files" in sql:
            read.append((sql, len(rows)))
        return rows

    monkeypatch.setattr(db, "query", spy)
    timings = {}
    for name, params in {"name": {"sort": "name"}, "tagCount": {"sort": "tagCount", "direction": "desc"}, "status": {"status": "pending", "sort": "size"}}.items():
        read.clear()
        start = time.perf_counter()
        page = client.get(FILES, params=params).json()
        timings[name] = round(time.perf_counter() - start, 3)
        assert len(page["files"]) == DEFAULT_PAGE and page["hasMore"] is True and page["nextCursor"]
        assert read and all(rows <= DEFAULT_PAGE + 1 for _, rows in read), read
        assert not any(sql.lstrip().startswith("SELECT COUNT") for sql, _ in read)  # no count of the whole library
    with capsys.disabled():
        print(f"\n20,000 files, first page timings in seconds: {timings}")
    assert max(timings.values()) < 3.0, timings


def test_a_cursor_with_a_number_too_large_for_sqlite_is_refused_as_a_bad_cursor():
    import base64
    import json

    from collector_server.tagging.file_cursor import BadFileCursor, decode_cursor

    def encode(payload):
        return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")

    for payload in (
        {"s": "size", "d": "asc", "k": 10**30, "i": 1},
        {"s": "size", "d": "asc", "k": -(10**30), "i": 1},
        {"s": "dateAdded", "d": "desc", "k": 2**63, "i": 1},
        {"s": "name", "d": "asc", "k": "a.mp4", "i": 10**30},
    ):
        try:
            decode_cursor(encode(payload))
        except BadFileCursor:
            pass
        else:
            raise AssertionError(f"accepted {payload}")
