import json
from datetime import timedelta

import pytest

from collector_server.shared.openrouter import OpenRouterError, VisionModel
from collector_server.tagging.model_catalog import FALLBACK_MODELS, ModelCatalog
from collector_server.tagging.options_repository import TaggingOptionsRepository

from .support import FakeSend, make_client, register, write_png

OPTIONS = "/api/tagging/options"
MODELS = "/api/tagging/models"


def answer():
    return json.dumps([{"name": "balance", "confidence": 0.9}])


@pytest.fixture
def image(db, tmp_path):
    write_png(tmp_path / "a.png", 400, 400)
    return register(db, tmp_path, "a.png")


def ready(db, image, **kwargs):
    send = FakeSend(answer())
    client = make_client(db, send, **kwargs)
    client.post("/api/tagging/tags", json={"name": "balance"})
    return client, send


def tag(client, file_id):
    return client.post(f"/api/tagging/files/{file_id}/tag")


# Option storage

def test_the_model_option_starts_empty_and_shows_what_the_pipeline_model_is(db):
    assert make_client(db, model="pipe/model").get(OPTIONS).json() == {"engine": "ai", "maxTags": 5, "imageMaxEdge": 1024, "threshold": 0.6, "model": None, "videoFrameMode": "spread", "videoFrameCount": 6, "videoFramePosition": 50, "videoInput": "frames", "proxyQuality": "low", "concurrency": 2, "autoResume": True, "defaultModel": "pipe/model"}


def test_the_model_can_be_set_and_is_kept_with_the_other_options(db):
    client = make_client(db)
    client.patch(OPTIONS, json={"maxTags": 3})
    body = client.patch(OPTIONS, json={"model": "  vendor/vision  "}).json()
    assert (body["model"], body["maxTags"]) == ("vendor/vision", 3)
    assert TaggingOptionsRepository(db).get().model == "vendor/vision"


@pytest.mark.parametrize("empty", [None, "", "   "])
def test_the_model_is_cleared_by_null_or_empty(db, empty):
    client = make_client(db)
    client.patch(OPTIONS, json={"model": "vendor/vision"})
    assert client.patch(OPTIONS, json={"model": empty}).json()["model"] is None
    assert client.get(OPTIONS).json()["model"] is None


def test_leaving_the_model_out_leaves_it_as_it_was(db):
    client = make_client(db)
    client.patch(OPTIONS, json={"model": "vendor/vision"})
    assert client.patch(OPTIONS, json={"maxTags": 2}).json()["model"] == "vendor/vision"


@pytest.mark.parametrize("bad", ["has space/model", "a\tb", "x" * 201, "a\u200bb", "a\u00a0b", "a\u2028b", "a\u2029b", "a\x00b", "a\u2060b", "a\ufeffb", "a\u3000b"])
def test_a_model_with_spaces_or_too_long_is_refused_and_changes_nothing(db, bad):
    client = make_client(db)
    client.patch(OPTIONS, json={"model": "vendor/vision"})
    response = client.patch(OPTIONS, json={"model": bad, "maxTags": 2})
    assert response.status_code == 400
    assert "model" in response.json()["detail"].lower()
    assert client.get(OPTIONS).json()["model"] == "vendor/vision"
    assert client.get(OPTIONS).json()["maxTags"] == 5


@pytest.mark.parametrize("bad", [5, 1.5, True, ["a/b"], {"id": "a/b"}])
def test_a_model_that_is_not_text_is_a_plain_400_and_changes_nothing(db, bad):
    client = make_client(db)
    client.patch(OPTIONS, json={"model": "vendor/vision"})
    response = client.patch(OPTIONS, json={"model": bad, "maxTags": 2})
    assert response.status_code == 400
    assert isinstance(response.json()["detail"], str)
    assert "model" in response.json()["detail"].lower()
    assert client.get(OPTIONS).json()["model"] == "vendor/vision"
    assert client.get(OPTIONS).json()["maxTags"] == 5


def test_a_model_of_the_longest_allowed_length_is_accepted(db):
    assert make_client(db).patch(OPTIONS, json={"model": "x" * 200}).status_code == 200


# Resolution

def test_the_tagging_option_overrides_the_pipeline_model(db, image):
    client, send = ready(db, image, model="pipe/model")
    client.patch(OPTIONS, json={"model": "vendor/vision"})
    stamp = tag(client, image).json()["stamp"]
    assert send.calls[0][0] == "vendor/vision"
    assert stamp["model"] == "vendor/vision"


def test_with_no_option_the_pipeline_model_is_used_and_stamped(db, image):
    client, send = ready(db, image, model="pipe/model")
    assert tag(client, image).json()["stamp"]["model"] == "pipe/model"
    assert send.calls[0][0] == "pipe/model"


def test_clearing_the_option_falls_back_to_the_pipeline_model(db, image):
    client, send = ready(db, image, model="pipe/model")
    client.patch(OPTIONS, json={"model": "vendor/vision"})
    client.patch(OPTIONS, json={"model": None})
    assert tag(client, image).json()["stamp"]["model"] == "pipe/model"


def test_changing_the_option_affects_the_next_tag_only_never_old_stamps(db, tmp_path, image):
    register(db, tmp_path, "b.png")
    write_png(tmp_path / "b.png", 400, 400)
    client, send = ready(db, image, model="pipe/model")
    client.patch(OPTIONS, json={"model": "first/model"})
    tag(client, image)
    client.patch(OPTIONS, json={"model": "second/model"})
    files = {f["name"]: f for f in client.get("/api/tagging/files").json()["files"]}
    assert files["a.png"]["stamp"]["model"] == "first/model"
    second = tag(client, 2).json()
    assert second["stamp"]["model"] == "second/model"
    again = {f["name"]: f for f in client.get("/api/tagging/files").json()["files"]}
    assert again["a.png"]["stamp"]["model"] == "first/model"


# Suggestions

class FakeFetch:
    def __init__(self, models=None, error=None):
        self.models, self.error, self.calls = models or [], error, 0

    def __call__(self):
        self.calls += 1
        if self.error:
            raise self.error
        return self.models


def catalog(fetch, clock):
    return ModelCatalog(fetch, clock)


def test_the_catalog_returns_the_fetched_models_without_a_note(clock):
    fetch = FakeFetch([VisionModel(id="a/b", name="A B")])
    suggestions = catalog(fetch, clock).suggestions()
    assert [m.id for m in suggestions.models] == ["a/b"]
    assert suggestions.note is None


def test_the_catalog_remembers_the_list_for_an_hour_then_asks_again(clock):
    fetch = FakeFetch([VisionModel(id="a/b", name="A B")])
    models = catalog(fetch, clock)
    models.suggestions()
    clock.advance(minutes=59)
    models.suggestions()
    assert fetch.calls == 1
    clock.advance(minutes=2)
    models.suggestions()
    assert fetch.calls == 2


def test_a_failed_fetch_gives_the_built_in_list_and_a_note_and_is_tried_again_next_time(clock):
    fetch = FakeFetch(error=OpenRouterError("Could not load the model list"))
    models = catalog(fetch, clock)
    first = models.suggestions()
    assert [m.id for m in first.models] == ["nvidia/nemotron-3.5-super-vl"]
    assert [m.id for m in FALLBACK_MODELS] == [m.id for m in first.models]
    assert first.note and "could not be loaded" in first.note
    models.suggestions()
    assert fetch.calls == 2


@pytest.mark.parametrize("unusable", [["a/b", "c/d"], [VisionModel(id="a/b", name="A"), "c/d"], "text", 5, None, {"a": 1}])
def test_an_unusable_fetch_result_falls_back_and_is_not_kept(clock, unusable):
    fetch = FakeFetch()
    fetch.models = unusable
    models = catalog(fetch, clock)
    first = models.suggestions()
    assert first.note
    assert [m.id for m in first.models] == [m.id for m in FALLBACK_MODELS]
    models.suggestions()
    assert fetch.calls == 2


def test_an_empty_live_list_also_falls_back(clock):
    assert catalog(FakeFetch([]), clock).suggestions().note


def test_the_models_endpoint_answers_with_the_suggestions(db, clock):
    fetch = FakeFetch([VisionModel(id="a/b", name="A B")])
    client = make_client(db, models=catalog(fetch, clock))
    assert client.get(MODELS).json() == {"models": [{"id": "a/b", "name": "A B", "video": False}], "note": None}


def test_the_models_endpoint_does_not_fail_when_the_list_cannot_be_loaded(db, clock):
    client = make_client(db, models=catalog(FakeFetch(error=OpenRouterError("x")), clock))
    response = client.get(MODELS)
    assert response.status_code == 200
    assert response.json()["models"][0]["id"] == "nvidia/nemotron-3.5-super-vl"
    assert "could not be loaded" in response.json()["note"]


def test_an_unexpected_fetch_failure_also_falls_back(db, clock):
    client = make_client(db, models=catalog(FakeFetch(error=ValueError("bad")), clock))
    assert client.get(MODELS).status_code == 200


def test_the_models_endpoint_says_which_models_take_video(db, clock):
    fetch = FakeFetch([VisionModel(id="a/b", name="A B", video=True), VisionModel(id="c/d", name="C D")])
    assert [(m["id"], m["video"]) for m in make_client(db, models=catalog(fetch, clock)).get(MODELS).json()["models"]] == [("a/b", True), ("c/d", False)]


def test_the_built_in_default_model_is_known_to_take_video(clock):
    first = catalog(FakeFetch(error=OpenRouterError("x")), clock).suggestions()
    assert [(m.id, m.video) for m in first.models] == [("nvidia/nemotron-3.5-super-vl", True)]
