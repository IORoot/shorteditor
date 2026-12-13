from collector_server.production import start_points
from collector_server.production.start_points import defaults_of, fingerprint, known_fingerprints, ran_with
from collector_server.production.stages.order_clips import OrderClips


def settings(**changes):
    values = {"orderBy": "random", "direction": "oldest_first", "seed": 0, "fallback": "none", "limit": 0}
    values.update(changes)
    return values


def test_a_run_from_before_a_setting_existed_still_matches_when_that_setting_is_at_its_default():
    saved_before_limit = fingerprint({k: v for k, v in settings().items() if k != "limit"}, {})
    assert saved_before_limit in known_fingerprints(settings(), defaults_of(OrderClips), {})


def test_a_setting_changed_from_its_default_still_counts_as_a_change():
    saved_before_limit = fingerprint({k: v for k, v in settings().items() if k != "limit"}, {})
    assert saved_before_limit not in known_fingerprints(settings(seed=3), defaults_of(OrderClips), {})


def test_the_board_does_not_redo_the_fingerprint_work_on_every_refresh(monkeypatch):
    calls = []
    real = start_points.fingerprint
    monkeypatch.setattr(start_points, "fingerprint", lambda *args: calls.append(1) or real(*args))
    values = {f"s{n}": 0 for n in range(10)}
    unchanged, changed = real(values, {}), real({**values, "s0": 1}, {})

    assert ran_with(unchanged, values, values, {})
    assert len(calls) == 1  # the usual case is found on the first try
    calls.clear()
    assert not ran_with(changed, values, values, {})
    assert len(calls) == 2 ** 10
    calls.clear()
    assert not ran_with(changed, values, values, {})
    assert calls == []
