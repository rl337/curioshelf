"""FastAPI application factory for CurioShelf web UI."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from curioshelf.web.routes import api

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app() -> FastAPI:
    app = FastAPI(
        title="CurioShelf",
        description=(
            "REST API for CurioShelf production asset manager. "
            "The browser UI and agents share these endpoints."
        ),
        version="0.1.0",
    )
    app.include_router(api)

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

    return app
