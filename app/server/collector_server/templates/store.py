from __future__ import annotations

import json

from collector_server.shared.database import Database
from collector_server.shared.errors import NotFoundError
from collector_server.shared.templates import SavedTemplate, TextLayer


class TemplateStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    def list(self) -> list[SavedTemplate]:
        return [self._row(row) for row in self._db.query("SELECT id, name, shape, layers FROM templates ORDER BY id")]

    def get(self, template_id: int) -> SavedTemplate | None:
        rows = self._db.query("SELECT id, name, shape, layers FROM templates WHERE id = ?", (template_id,))
        return self._row(rows[0]) if rows else None

    def create(self, name: str, shape: str) -> SavedTemplate:
        cursor = self._db.execute("INSERT INTO templates (name, shape, layers) VALUES (?, ?, '[]')", (name, shape))
        return self.get(cursor.lastrowid)  # type: ignore[return-value]

    def save(self, template_id: int, name: str, shape: str, layers: list[TextLayer]) -> SavedTemplate:
        if self.get(template_id) is None:
            raise NotFoundError(f"There is no template {template_id}")
        payload = json.dumps([layer.model_dump(by_alias=True) for layer in layers])
        self._db.execute("UPDATE templates SET name = ?, shape = ?, layers = ? WHERE id = ?", (name, shape, payload, template_id))
        found = self.get(template_id)
        assert found is not None
        return found

    @staticmethod
    def _row(row) -> SavedTemplate:  # noqa: ANN001
        layers = [TextLayer.model_validate(item) for item in json.loads(row["layers"])]
        return SavedTemplate(id=row["id"], name=row["name"], shape=row["shape"], layers=layers)
