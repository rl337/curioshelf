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
    s = get_session()
    s.fixed_project = root
    # the project's own universe (its sqlite catalogue) is the one open universe
    from curioshelf.kinds.sqlite_store import has_catalogue, universe_id

    if has_catalogue(root):
        s.app.open_cms_universe(universe_id(root), repo_root=root, principal="system")


def create_app(
    project: str | Path | None = None,
    *,
    create: bool | None = None,
    auth: str | None = None,
    projects_root: str | Path | None = None,
    files_root: str | Path | None = None,
    idle_minutes: float | None = None,
) -> FastAPI:
    """Build the app.  With ``project`` (or ``CURIOSHELF_PROJECT``) the server is fixed to that project;
    ``auth`` (or ``CURIOSHELF_AUTH``) is ``none``, ``token`` or ``mtls`` (client certificate, enforced per connection)."""
    project = project or os.environ.get("CURIOSHELF_PROJECT") or None
    projects_root = projects_root or os.environ.get("CURIOSHELF_PROJECTS_ROOT") or None
    files_root = files_root or os.environ.get("CURIOSHELF_FILES_ROOT") or None
    if projects_root and project:
        raise SystemExit("use either a fixed project or a projects root, not both")
    if create is None:
        create = os.environ.get("CURIOSHELF_CREATE") == "1"
    auth = (auth or os.environ.get("CURIOSHELF_AUTH") or "none").lower()
    if auth not in {"none", "token", "mtls"}:
        raise SystemExit(f"unknown auth mode {auth!r} (none|token|mtls)")
    if auth in ("token", "mtls") and not (project or projects_root):
        raise SystemExit(f"{auth} auth needs --project or --projects-root")
    if auth == "mtls" and not os.environ.get("CURIOSHELF_TLS_ALLOW_CN"):
        # mtls is enforced by the connection guard that curioshelf-web installs; never run it unguarded
        raise SystemExit(
            "mtls auth must be started through curioshelf-web (--tls-client-ca, --tls-allow-cn)"
        )
    if projects_root:
        from curioshelf.web.hub import Hub, create_hub_app

        idle = (
            idle_minutes
            if idle_minutes is not None
            else float(os.environ.get("CURIOSHELF_IDLE_MINUTES", "30"))
        )
        hub = Hub(
            Path(projects_root), Path(files_root) if files_root else None, idle * 60
        )
        app = create_hub_app(hub)
        app.add_middleware(
            AuthMiddleware,
            config=ServerConfig(
                token_auth=auth == "token", projects_root=hub.projects_root
            ),
        )
        return app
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
