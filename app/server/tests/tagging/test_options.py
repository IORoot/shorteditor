from collector_server.tagging.options_repository import TaggingOptionsRepository

from .support import make_client

OPTIONS = "/api/tagging/options"


def test_options_start_with_their_defaults(db):
    assert make_client(db).get(OPTIONS).json() == {"maxTags": 5, "imageMaxEdge": 1024, "threshold": 0.6, "model": None, "defaultModel": "some/model"}


def test_options_can_be_changed_one_at_a_time_and_are_kept(db):
    client = make_client(db)
    assert client.patch(OPTIONS, json={"maxTags": 3}).json() == {"maxTags": 3, "imageMaxEdge": 1024, "threshold": 0.6, "model": None, "defaultModel": "some/model"}
    assert client.patch(OPTIONS, json={"imageMaxEdge": 512}).json() == {"maxTags": 3, "imageMaxEdge": 512, "threshold": 0.6, "model": None, "defaultModel": "some/model"}
    assert TaggingOptionsRepository(db).get().image_max_edge == 512  # a new repository over the same database sees them


def test_options_out_of_range_are_refused_with_a_plain_message(db):
    client = make_client(db)
    response = client.patch(OPTIONS, json={"maxTags": 0})
    assert response.status_code == 400
    assert "Tags per file" in response.json()["detail"]
    assert client.patch(OPTIONS, json={"imageMaxEdge": 10}).status_code == 400
    assert client.get(OPTIONS).json() == {"maxTags": 5, "imageMaxEdge": 1024, "threshold": 0.6, "model": None, "defaultModel": "some/model"}
