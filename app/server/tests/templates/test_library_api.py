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


def test_a_template_keeps_its_grid_settings_and_a_new_one_starts_with_defaults(tmp_path):
    client, db = api(tmp_path)
    made = client.post(BASE, json={"name": "Title", "shape": "9:16"}).json()
    assert made["grid"]["visible"] is False
    assert made["grid"]["snap"] is False
    assert made["grid"]["columnsBy"] == "count" and made["grid"]["columns"] == 12
    saved = client.put(
        f"{BASE}/{made['id']}",
        json={
            "name": "Title",
            "shape": "9:16",
            "layers": [],
            "grid": {
                "visible": True,
                "snap": True,
                "columnsBy": "size",
                "columns": 80,
                "rowsBy": "count",
                "rows": 6,
                "margin": 40,
                "offsetX": 10,
                "offsetY": 20,
                "colour": "#ff0000",
                "opacity": 0.5,
            },
        },
    )
    assert saved.status_code == 200
    opened = client.get(f"{BASE}/{made['id']}").json()
    assert opened["grid"] == {
        "visible": True,
        "snap": True,
        "columnsBy": "size",
        "columns": 80,
        "rowsBy": "count",
        "rows": 6,
        "margin": 40,
        "offsetX": 10,
        "offsetY": 20,
        "colour": "#ff0000",
        "opacity": 0.5,
    }
    db.close()


def test_drawing_an_overlay_does_not_send_the_grid_to_the_render_page(tmp_path, monkeypatch):
    from collector_server.templates import service as templates_service

    seen = {}

    def fake_clip(page, out, **kwargs):
        seen["prepare"] = kwargs["prepare"]
        out.write_bytes(b"clip")

    monkeypatch.setattr(templates_service, "make_overlay_clip", fake_clip)
    client, db = api(tmp_path)
    made = client.post(BASE, json={"name": "Title", "shape": "1:1"}).json()
    client.put(
        f"{BASE}/{made['id']}",
        json={
            "name": "Title",
            "shape": "1:1",
            "layers": [{"kind": "text", "text": "Hello", "x": 40, "y": 80, "width": 200, "height": 60, "color": "#ffffff", "fontSize": 48}],
            "grid": {"visible": True, "snap": True, "columnsBy": "count", "columns": 4, "rowsBy": "count", "rows": 4, "margin": 0, "offsetX": 0, "offsetY": 0, "colour": "#ff0000", "opacity": 1},
        },
    )
    from collector_server.templates.service import TemplateService
    from collector_server.templates.store import TemplateStore

    service = TemplateService(TemplateStore(db), ui_origin="http://127.0.0.1:9")
    template = service.require(made["id"])
    out = tmp_path / "overlay.mov"
    service.draw_overlay(template, width=108, height=108, fps=10, seconds=0.2, out=str(out))
    assert "grid" not in seen["prepare"]
    assert "Hello" in seen["prepare"]
    db.close()
