import os
import re
import threading
import time
from pathlib import Path

import pytest

from collector_server.tagging.proxy_cache import ProxyCache

from .support import make_client

PROXIES = "/api/tagging/proxies"
SAFE_NAME = re.compile(r"^[0-9a-f]{64}\.mp4$")


def writer(content: bytes = b"proxy"):
    calls = []

    def make(target: str) -> None:
        calls.append(target)
        Path(target).write_bytes(content)

    make.calls = calls  # type: ignore[attr-defined]
    return make


@pytest.fixture
def cache(db, tmp_path):
    return ProxyCache(str(tmp_path / "proxies"), db)


def test_a_proxy_is_made_once_and_reused_for_the_same_file_and_quality(cache):
    make = writer()
    first = cache.get_or_make("100-abc", "low", make)
    second = cache.get_or_make("100-abc", "low", make)
    assert first == second and len(make.calls) == 1


def test_another_quality_or_another_file_is_another_proxy(cache):
    make = writer()
    paths = {cache.get_or_make("100-abc", "low", make), cache.get_or_make("100-abc", "high", make), cache.get_or_make("200-def", "low", make)}
    assert len(paths) == 3 and len(make.calls) == 3


@pytest.mark.parametrize("fingerprint", ["../../etc/passwd", "a b/é😀 .mp4", "/abs/olute", "x\x00y", "..", ""])
def test_the_name_is_a_safe_hash_whatever_the_fingerprint(cache, tmp_path, fingerprint):
    path = Path(cache.get_or_make(fingerprint, "low", writer()))
    assert path.parent == tmp_path / "proxies" and SAFE_NAME.match(path.name)


def test_a_crash_while_making_leaves_no_file_and_the_next_try_makes_it_again(cache, tmp_path):
    class Crash(BaseException):
        pass

    def crashing(target: str) -> None:
        Path(target).write_bytes(b"half")
        raise Crash()

    with pytest.raises(Crash):
        cache.get_or_make("100-abc", "low", crashing)
    assert list((tmp_path / "proxies").iterdir()) == []
    path = cache.get_or_make("100-abc", "low", writer(b"whole"))
    assert Path(path).read_bytes() == b"whole"


def test_a_half_file_left_by_a_killed_process_is_cleared_and_never_used(cache, tmp_path):
    final = Path(cache.get_or_make("100-abc", "low", writer()))
    final.unlink()
    (final.parent / (final.name + ".tmp")).write_bytes(b"half")  # what a killed process leaves
    path = Path(cache.get_or_make("100-abc", "low", writer(b"whole")))
    assert path.read_bytes() == b"whole" and [p.name for p in path.parent.iterdir()] == [path.name]


def test_an_empty_proxy_file_is_not_a_valid_proxy_and_is_made_again(cache, tmp_path):
    final = Path(cache.get_or_make("100-abc", "low", writer()))
    final.write_bytes(b"")
    assert Path(cache.get_or_make("100-abc", "low", writer(b"whole"))).read_bytes() == b"whole"


def test_two_requests_at_once_make_it_once_and_neither_sees_a_half_file(cache):
    def slow(target: str) -> None:
        makes.append(1)
        Path(target).write_bytes(b"ha")
        time.sleep(0.2)
        Path(target).write_bytes(b"half-and-half")

    results: list[bytes] = []
    makes: list[int] = []

    def request():
        path = cache.get_or_make("100-abc", "low", slow)
        results.append(Path(path).read_bytes())

    threads = [threading.Thread(target=request) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == [b"half-and-half"] * 2 and len(makes) == 1


def test_stats_count_proxies_and_their_size(cache):
    assert (cache.stats().count, cache.stats().bytes) == (0, 0)  # no folder yet
    cache.get_or_make("1-a", "low", writer(b"12345"))
    cache.get_or_make("2-b", "low", writer(b"123"))
    assert (cache.stats().count, cache.stats().bytes) == (2, 8)


def test_clearing_removes_proxies_and_stale_temp_files_only_from_the_folder(cache, tmp_path):
    cache.get_or_make("1-a", "low", writer(b"12345"))
    folder = tmp_path / "proxies"
    stale = folder / ("0" * 64 + ".mp4.tmp")
    stale.write_bytes(b"12")
    keep = folder / "notes.txt"
    keep.write_text("not a proxy")
    inner = folder / "sub"
    inner.mkdir()
    inside = inner / ("1" * 64 + ".mp4")
    inside.write_bytes(b"deep")
    outside = tmp_path / ("2" * 64 + ".mp4")
    outside.write_bytes(b"outside")
    cleared = cache.clear()
    assert (cleared.removed, cleared.bytes) == (2, 7)
    assert keep.exists() and inside.exists() and outside.exists()
    assert (cache.stats().count, cache.stats().bytes) == (0, 0)


def test_a_link_in_the_folder_to_a_file_outside_is_not_followed_or_deleted_through(cache, tmp_path):
    cache.get_or_make("1-a", "low", writer())
    outside = tmp_path / "precious.mp4"
    outside.write_bytes(b"precious")
    link = tmp_path / "proxies" / ("3" * 64 + ".mp4")
    link.symlink_to(outside)
    outside_folder = tmp_path / "elsewhere"
    outside_folder.mkdir()
    (outside_folder / ("4" * 64 + ".mp4")).write_bytes(b"other")
    (tmp_path / "proxies" / "folder-link").symlink_to(outside_folder, target_is_directory=True)
    cleared = cache.clear()
    assert cleared.removed == 1
    assert outside.read_bytes() == b"precious" and (outside_folder / ("4" * 64 + ".mp4")).read_bytes() == b"other"
    assert cache.stats().count == 0  # a link is not counted as a proxy either


def test_clearing_with_no_folder_yet_removes_nothing(cache):
    assert (cache.clear().removed, cache.clear().bytes) == (0, 0)


def test_the_proxies_endpoints_count_and_clear(db, tmp_path):
    folder = tmp_path / "proxies"
    client = make_client(db, proxy_folder=folder)
    assert client.get(PROXIES).json() == {"count": 0, "bytes": 0}
    ProxyCache(str(folder), db).get_or_make("1-a", "low", writer(b"12345"))
    assert client.get(PROXIES).json() == {"count": 1, "bytes": 5}
    assert client.delete(PROXIES).json() == {"removed": 1, "bytes": 5}
    assert client.get(PROXIES).json() == {"count": 0, "bytes": 0}


def test_a_file_that_cannot_be_deleted_is_skipped_when_clearing(cache, monkeypatch):
    cache.get_or_make("1-a", "low", writer())
    monkeypatch.setattr(os, "unlink", lambda path: (_ for _ in ()).throw(PermissionError(path)))
    assert cache.clear().removed == 0
