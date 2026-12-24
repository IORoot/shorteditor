from fastapi import FastAPI
from fastapi.testclient import TestClient

from collector_server.shared.database import Database
from collector_server.templates.api import build_router
from collector_server.templates.schema import ensure_schema
from collector_server.templates.service import TemplateService
from collector_server.templates.store import TemplateStore

BASE = "/api/templates"


def api(tmp_path):
    db = Database(str(tmp_path / "templates.db"))
    ensure_schema(db)
    app = FastAPI()
    app.include_router(build_router(TemplateService(TemplateStore(db))))
    return TestClient(app), db


def test_a_created_template_is_listed_and_can_be_opened(tmp_path):
    client, db = api(tmp_path)
    made = client.post(BASE, json={"name": "Title", "shape": "9:16"})
    assert made.status_code == 201
    body = made.json()
    assert body["name"] == "Title" and body["shape"] == "9:16" and body["layers"] == []
    listed = client.get(BASE).json()
    assert listed == [{"id": body["id"], "name": "Title", "shape": "9:16"}]
    opened = client.get(f"{BASE}/{body['id']}").json()
    assert opened["name"] == "Title" and opened["layers"] == []
    db.close()


def test_a_template_can_be_renamed_and_saved_with_a_text_layer(tmp_path):
    client, db = api(tmp_path)
    made = client.post(BASE, json={"name": "Title", "shape": "1:1"}).json()
    saved = client.put(
        f"{BASE}/{made['id']}",
        json={
            "name": "Lower third",
            "shape": "1:1",
            "layers": [{"kind": "text", "text": "Hello", "x": 40, "y": 80, "width": 200, "height": 60, "color": "#ff00ff", "fontSize": 48}],
        },
    )
    assert saved.status_code == 200
    opened = client.get(f"{BASE}/{made['id']}").json()
    assert opened["name"] == "Lower third"
    assert opened["layers"][0]["text"] == "Hello"
    assert opened["layers"][0]["x"] == 40 and opened["layers"][0]["color"] == "#ff00ff"
    db.close()


def test_opening_a_missing_template_says_so(tmp_path):
    client, db = api(tmp_path)
    missing = client.get(f"{BASE}/9")
    assert missing.status_code == 404
    db.close()
