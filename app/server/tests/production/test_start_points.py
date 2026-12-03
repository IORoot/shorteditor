from collector_server.production.start_points import defaults_of, fingerprint, known_fingerprints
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
