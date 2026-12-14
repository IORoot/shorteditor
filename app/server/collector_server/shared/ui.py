from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

API_PREFIX = "api"


def mount_ui(app: FastAPI, ui_folder: str) -> None:
    """Serve the built web app from ui_folder. Call after the API routers are included.

    Routes registered earlier win, so /api/... never reaches this fallback. Any other
    path returns its file in the build, or index.html so client-side routes survive a reload.
    """
    root = Path(ui_folder).resolve()
    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def serve_ui(path: str) -> FileResponse:
        if path == API_PREFIX or path.startswith(API_PREFIX + "/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index)
