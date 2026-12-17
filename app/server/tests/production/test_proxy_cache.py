import os

from collector_server.production.proxy_cache import PROXY, STRIP, ProxyCache


def made(size: int):
    return lambda: b"x" * size


def fetch(cache, *, batch=1, path="/mac/a.mp4", fingerprint="4|1.0", kind=PROXY, make=None):
    return cache.fetch(batch_id=batch, path=path, fingerprint=fingerprint, kind=kind, make=make or made(100))


def test_the_same_clip_is_made_once_and_a_changed_clip_gets_a_new_file(tmp_path):
    cache = ProxyCache(str(tmp_path))
    calls = []

    def make():
        calls.append(1)
        return b"x" * 10

    first = fetch(cache, make=make)
    assert fetch(cache, make=make) == first and len(calls) == 1
    assert fetch(cache, fingerprint="9|2.0", make=make) != first


def test_a_proxy_and_a_strip_of_one_clip_are_kept_apart(tmp_path):
    cache = ProxyCache(str(tmp_path))
    assert fetch(cache, kind=PROXY).endswith(".mp4") and fetch(cache, kind=STRIP).endswith(".jpg")


def test_when_the_worker_gives_nothing_the_file_kept_for_the_clip_is_used_or_none(tmp_path):
    cache = ProxyCache(str(tmp_path))
    assert fetch(cache, make=lambda: None) is None
    kept = fetch(cache)
    assert fetch(cache, fingerprint="changed", make=lambda: None) == kept


def test_the_cache_stays_under_its_cap_by_removing_the_least_recently_used_first(tmp_path):
    cache = ProxyCache(str(tmp_path), limit_bytes=250)
    old = fetch(cache, path="/mac/old.mp4")
    middle = fetch(cache, path="/mac/middle.mp4")
    os.utime(old, (1, 1))
    os.utime(middle, (2, 2))
    fetch(cache, path="/mac/old.mp4")  # using the oldest file makes it the most recently used
    newest = fetch(cache, path="/mac/new.mp4")
    assert cache.size() <= 250
    assert os.path.isfile(old) and os.path.isfile(newest) and not os.path.exists(middle)


def test_the_cap_counts_every_batch_together(tmp_path):
    cache = ProxyCache(str(tmp_path), limit_bytes=150)
    first = fetch(cache, batch=1)
    second = fetch(cache, batch=2, path="/mac/b.mp4")
    assert cache.size() <= 150 and not os.path.exists(first) and os.path.isfile(second)


def test_removing_a_batch_removes_only_its_files(tmp_path):
    cache = ProxyCache(str(tmp_path))
    gone = fetch(cache, batch=1)
    kept = fetch(cache, batch=2)
    cache.remove_batch(1)
    assert not os.path.exists(gone) and os.path.isfile(kept)
    cache.remove_batch(7)  # a batch with nothing kept is not an error


def test_ai_proxies_are_kept_apart_from_timeline_proxies_and_by_settings(tmp_path):
    from collector_server.production.proxy_cache import AI_PROXY

    cache = ProxyCache(str(tmp_path))
    timeline = fetch(cache, kind=PROXY)
    high = cache.fetch(batch_id=1, path="/mac/a.mp4", fingerprint="4|1.0", kind=AI_PROXY, make=made(100), variant="h720")
    low = cache.fetch(batch_id=1, path="/mac/a.mp4", fingerprint="4|1.0", kind=AI_PROXY, make=made(50), variant="h240")
    assert high.endswith(".mp4") and high != low and len({timeline, high, low}) == 3
    assert os.path.isfile(high) and os.path.isfile(low) and os.path.isfile(timeline)


def test_an_ai_proxy_is_never_replaced_by_one_made_at_other_settings(tmp_path):
    from collector_server.production.proxy_cache import AI_PROXY

    cache = ProxyCache(str(tmp_path))
    kept = cache.fetch(batch_id=1, path="/mac/a.mp4", fingerprint="4|1.0", kind=AI_PROXY, make=made(100), variant="h720")
    assert cache.fetch(batch_id=1, path="/mac/a.mp4", fingerprint="4|1.0", kind=AI_PROXY, make=lambda: None, variant="h360") is None
    assert os.path.isfile(kept)
