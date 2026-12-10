import json

import pytest

from collector_server.shared.openrouter import OpenRouterError, OpenRouterRefused
from collector_server.tagging.file_repository import FileRepository

from .support import FakeSend, make_client, register, write_png


def answer(*pairs):
    return json.dumps([{"name": name, "confidence": confidence} for name, confidence in pairs])


@pytest.fixture
def image(db, tmp_path):
    write_png(tmp_path / "a.png", 1600, 800)
    return register(db, tmp_path, "a.png")


def tag(client, file_id):
    return client.post(f"/api/tagging/files/{file_id}/tag")


def add_tags(client, *names, offered=True):
    return [client.post("/api/tagging/tags", json={"name": name, "offered": offered}).json() for name in names]


def test_an_image_is_tagged_with_the_offered_tags_the_model_chose(db, image):
    send = FakeSend(answer(("balance", 0.9), ("rail", 0.4)))
    client = make_client(db, send)
    add_tags(client, "balance", "rail", "vault")
    response = tag(client, image)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "tagged"
    assert body["tags"] == [{"name": "balance", "confidence": 0.9}, {"name": "rail", "confidence": 0.4}]


def test_the_model_is_sent_the_chosen_model_and_key_and_a_resized_jpeg(db, image):
    send = FakeSend(answer(("balance", 0.9)))
    client = make_client(db, send, key="secret", model="vendor/vision")
    add_tags(client, "balance")
    client.patch("/api/tagging/options", json={"imageMaxEdge": 400})
    tag(client, image)
    model, messages, key = send.calls[0]
    assert (model, key) == ("vendor/vision", "secret")
    assert send.image_url().startswith("data:image/jpeg;base64,")
    assert len(send.image_url()) < 20000  # a flat 400 pixel picture, not the original


def test_only_tags_offered_to_the_model_are_in_the_prompt_and_never_aliases(db, image):
    send = FakeSend(answer(("balance", 0.9)))
    client = make_client(db, send)
    balance, hidden = add_tags(client, "balance", "secret-tag")
    client.patch(f"/api/tagging/tags/{hidden['id']}", json={"offered": False})
    client.post(f"/api/tagging/tags/{balance['id']}/aliases", json={"alias": "equilibrium"})
    tag(client, image)
    text = send.prompt_text()
    assert "- balance" in text
    assert "secret-tag" not in text
    assert "equilibrium" not in text


def test_a_name_that_was_not_offered_is_not_applied(db, image):
    send = FakeSend(answer(("balance", 0.9), ("secret-tag", 0.99), ("parkour", 0.8)))
    client = make_client(db, send)
    balance, hidden = add_tags(client, "balance", "secret-tag")
    client.patch(f"/api/tagging/tags/{hidden['id']}", json={"offered": False})
    assert [t["name"] for t in tag(client, image).json()["tags"]] == ["balance"]


def test_only_the_best_tags_up_to_the_limit_are_kept(db, image):
    send = FakeSend(answer(("a", 0.1), ("b", 0.9), ("c", 0.5), ("d", 0.7)))
    client = make_client(db, send)
    add_tags(client, "a", "b", "c", "d")
    client.patch("/api/tagging/options", json={"maxTags": 2})
    assert [t["name"] for t in tag(client, image).json()["tags"]] == ["b", "d"]


def test_five_tags_are_kept_by_default(db, image):
    names = ["a", "b", "c", "d", "e", "f", "g"]
    send = FakeSend(answer(*[(n, 0.9 - i / 100) for i, n in enumerate(names)]))
    client = make_client(db, send)
    add_tags(client, *names)
    assert [t["name"] for t in tag(client, image).json()["tags"]] == names[:5]


def test_the_stamp_records_engine_model_vocabulary_version_input_and_time(db, image):
    send = FakeSend(answer(("balance", 0.9)))
    client = make_client(db, send, model="vendor/vision")
    add_tags(client, "balance", "rail")
    version = client.get("/api/tagging/tags").json()["vocabularyVersion"]
    client.patch("/api/tagging/options", json={"imageMaxEdge": 600})
    stamp = tag(client, image).json()["stamp"]
    assert stamp["engine"] == "openrouter"
    assert stamp["model"] == "vendor/vision"
    assert stamp["vocabularyVersion"] == version
    assert stamp["inputSettings"] == {"kind": "image", "maxEdge": 600}
    assert stamp["taggedAt"]


def test_tagging_changes_the_status_and_drops_the_pending_count(db, tmp_path, image):
    register(db, tmp_path, "other.png")
    client = make_client(db, FakeSend(answer(("balance", 0.9))))
    add_tags(client, "balance")
    assert FileRepository(db).pending_counts() == {1: 2}
    tag(client, image)
    assert FileRepository(db).pending_counts() == {1: 1}
    assert client.get("/api/tagging/folders").json()[0]["pendingCount"] == 1


def test_tagging_again_replaces_the_tags_and_the_stamp(db, image):
    send = FakeSend(answer(("balance", 0.9)))
    client = make_client(db, send, model="first/model")
    add_tags(client, "balance", "rail")
    tag(client, image)
    send.answer = answer(("rail", 0.6))
    again = make_client(db, send, model="second/model")
    body = tag(again, image).json()
    assert body["tags"] == [{"name": "rail", "confidence": 0.6}]
    assert body["stamp"]["model"] == "second/model"
    assert db.query("SELECT COUNT(*) AS n FROM tagging_file_tags")[0]["n"] == 1
    assert db.query("SELECT COUNT(*) AS n FROM tagging_stamps")[0]["n"] == 1


def test_a_valid_answer_with_no_matching_tags_still_marks_the_file_tagged(db, image):
    client = make_client(db, FakeSend("[]"))
    add_tags(client, "balance")
    body = tag(client, image).json()
    assert body["status"] == "tagged" and body["tags"] == []


def test_an_unreadable_answer_leaves_the_file_pending_with_a_message(db, image):
    client = make_client(db, FakeSend("Sorry, I cannot help"))
    add_tags(client, "balance")
    response = tag(client, image)
    assert response.status_code == 502
    assert "could not be read" in response.json()["detail"]
    assert FileRepository(db).pending_counts() == {1: 1}


def test_with_no_offered_tags_the_model_is_not_called(db, image):
    send = FakeSend(answer(("balance", 0.9)))
    client = make_client(db, send)
    (hidden,) = add_tags(client, "balance")
    client.patch(f"/api/tagging/tags/{hidden['id']}", json={"offered": False})
    response = tag(client, image)
    assert response.status_code == 400
    assert response.json()["detail"] == "Add some tags offered to the AI model first"
    assert send.calls == []


def test_with_no_key_the_model_is_not_called(db, image):
    send = FakeSend(answer(("balance", 0.9)))
    client = make_client(db, send, key=None)
    add_tags(client, "balance")
    response = tag(client, image)
    assert response.status_code == 400
    assert response.json()["detail"] == "Add your OpenRouter key in Settings"
    assert send.calls == []


def test_a_video_is_refused(db, tmp_path):
    video = register(db, tmp_path, "v.mp4", kind="video")
    send = FakeSend(answer(("balance", 0.9)))
    client = make_client(db, send)
    add_tags(client, "balance")
    response = tag(client, video)
    assert response.status_code == 400
    assert response.json()["detail"] == "Video tagging is not available yet"
    assert send.calls == []


def test_an_unknown_file_is_not_found(db):
    assert tag(make_client(db), 99).status_code == 404


def test_an_unreadable_image_gives_a_message_and_stays_pending(db, tmp_path):
    (tmp_path / "bad.jpg").write_bytes(b"not an image")
    file_id = register(db, tmp_path, "bad.jpg")
    send = FakeSend(answer(("balance", 0.9)))
    client = make_client(db, send)
    add_tags(client, "balance")
    response = tag(client, file_id)
    assert response.status_code == 400
    assert "could not be read" in response.json()["detail"]
    assert send.calls == []
    assert FileRepository(db).pending_counts() == {1: 1}


def test_an_openrouter_error_becomes_its_message(db, image):
    client = make_client(db, FakeSend(error=OpenRouterError("Could not reach OpenRouter. Check the connection")))
    add_tags(client, "balance")
    response = tag(client, image)
    assert response.status_code == 502
    assert response.json()["detail"] == "Could not reach OpenRouter. Check the connection"
    assert FileRepository(db).pending_counts() == {1: 1}


def test_a_refused_image_stays_pending_and_says_so(db, image):
    client = make_client(db, FakeSend(error=OpenRouterRefused()))
    add_tags(client, "balance")
    response = tag(client, image)
    assert response.status_code == 422
    assert "left pending" in response.json()["detail"]
    assert FileRepository(db).pending_counts() == {1: 1}


def test_the_key_is_not_in_any_message(db, image):
    client = make_client(db, FakeSend(error=OpenRouterError("nope")), key="very-secret-key")
    add_tags(client, "balance")
    assert "very-secret-key" not in tag(client, image).text


@pytest.mark.parametrize("error", [json.JSONDecodeError("Expecting value", "<html>", 0), ValueError("bad"), OSError("reset")])
def test_an_unexpected_failure_from_the_send_gives_a_plain_message_and_changes_nothing(db, image, error):
    send = FakeSend(answer(("balance", 0.9)))
    client = make_client(db, send)
    add_tags(client, "balance")
    assert tag(client, image).status_code == 200
    before = db.query("SELECT * FROM tagging_file_tags"), db.query("SELECT * FROM tagging_stamps")
    send.error = error
    response = tag(client, image)
    assert response.status_code == 502
    assert response.json()["detail"] == "OpenRouter sent an answer that could not be read, so the file was left as it was. Try again"
    assert (db.query("SELECT * FROM tagging_file_tags"), db.query("SELECT * FROM tagging_stamps")) == before
