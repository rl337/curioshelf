"""FastAPI application factory for CurioShelf web UI."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from curioshelf.web.auth import AuthMiddleware, ServerConfig
from curioshelf.web.import_routes import router as import_router
from curioshelf.web.routes import api
from curioshelf.web.session import get_session

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _open_fixed_project(root: Path, create: bool) -> None:
    # through the desk, not the bare session: the desk loads the kind catalogue that import/export use
    desk = get_session().desk
    if not (root / "curioshelf.json").is_file():
        if not create:
            raise SystemExit(
                f"{root} is not a CurioShelf project (no curioshelf.json); pass --create to make one there"
            )
        out = desk.create_project(name=root.name, path=str(root))
    else:
        out = desk.open_project(path=str(root))
    if not out.get("ok"):
        raise SystemExit(f"could not open project {root}: {out}")


def create_app(
    project: str | Path | None = None,
    *,
    create: bool | None = None,
    auth: str | None = None,
) -> FastAPI:
    """Build the app.  With ``project`` (or ``CURIOSHELF_PROJECT``) the server is fixed to that project;
    ``auth`` (or ``CURIOSHELF_AUTH``) is ``none``, ``token`` or ``mtls`` (client certificate, enforced per connection)."""
    project = project or os.environ.get("CURIOSHELF_PROJECT") or None
    if create is None:
        create = os.environ.get("CURIOSHELF_CREATE") == "1"
    auth = (auth or os.environ.get("CURIOSHELF_AUTH") or "none").lower()
    if auth not in {"none", "token", "mtls"}:
        raise SystemExit(f"unknown auth mode {auth!r} (none|token|mtls)")
    if auth in ("token", "mtls") and not project:
        raise SystemExit(f"{auth} auth needs a fixed project (--project)")
    if auth == "mtls" and not os.environ.get("CURIOSHELF_TLS_ALLOW_CN"):
        # mtls is enforced by the connection guard that curioshelf-web installs; never run it unguarded
        raise SystemExit(
            "mtls auth must be started through curioshelf-web (--tls-client-ca, --tls-allow-cn)"
        )
    config = ServerConfig(
        project=Path(project).resolve() if project else None, token_auth=auth == "token"
    )
    if config.project is not None:
        _open_fixed_project(config.project, create)

    app = FastAPI(
        title="CurioShelf",
        description=(
            "REST API for CurioShelf production asset manager. "
            "The browser UI and agents share these endpoints."
        ),
        version="0.1.0",
    )
    app.include_router(api)
    app.include_router(import_router)
    app.add_middleware(AuthMiddleware, config=config)

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(STATIC_DIR / "index.html")

    return app
