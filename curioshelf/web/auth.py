"""Bearer-token auth and fixed-project mode for the web API (GA-13).

The API used to be open.  A server that is reachable from anywhere but its own machine must not be, so:

* ``auth="token"``: every ``/api/v1`` call except ``/health`` needs ``Authorization: Bearer <token>``, where the token was issued
  for the served project (``curioshelf-web issue-token``).  Writes (anything but GET/HEAD) need the ``project`` scope, tool
  execution the ``tools`` scope.  The static UI files are public; they hold no data.
* A *fixed project* (``--project``) is opened at startup and cannot be changed over the network.  The routes that take a path on
  the server's disk (open/create/close a project, import a source or media file by path) are refused, so a token holder cannot
  point the server at, or read, arbitrary directories.  Data goes in through ``/import`` and ``/blobs``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from curioshelf.host.tokens import DefaultTokenService

PREFIX = "/api/v1"
PUBLIC = {"/health"}
PRINCIPAL_HEADER = b"x-curioshelf-principal"
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
TOOL_PATHS = {"/tools/execute"}
# routes that take a path on the server's own disk
PATH_ROUTES = {
    "/project/create",
    "/project/open",
    "/project/close",
    "/sources/import",
    "/cms/media-add",
    "/cms/open-run",  # opens a run folder by id under a path
    "/cms/execute",  # any registered CMS op, many of which take paths
}


@dataclass
class ServerConfig:
    project: Path | None = None
    token_auth: bool = False
    # hub mode: many projects below this folder; admin tokens live in <projects_root>/.hub
    projects_root: Path | None = None

    @property
    def locked(self) -> bool:
        return self.project is not None or self.projects_root is not None

    def token_roots(self, name: str | None) -> list[Path]:
        """Folders whose token files may authenticate a request: the hub's (admin, any project) and the project's own."""
        if self.projects_root is not None:
            roots = [self.projects_root / ".hub"]
            if name and re.match(r"^[a-z0-9][a-z0-9._-]{0,62}$", name):
                roots.append(self.projects_root / name)
            return roots
        return [self.project] if self.project is not None else []


class AuthMiddleware:
    """Pure ASGI (not BaseHTTPMiddleware) so request bodies still stream into the import and blob routes."""

    def __init__(
        self,
        app: ASGIApp,
        config: ServerConfig,
        tokens: DefaultTokenService | None = None,
    ) -> None:
        self.app, self.config = app, config
        self.tokens = tokens or DefaultTokenService()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(PREFIX):
            return await self.app(scope, receive, send)
        rel = scope["path"][len(PREFIX) :].rstrip("/") or "/"
        headers = scope.get("headers") or []
        denied, who = self._check(rel, scope["method"], headers)
        if denied is not None:
            return await denied(scope, receive, send)
        # the principal is ours to state: drop any the client sent, add the authenticated one (workers behind the hub
        # trust it because only the hub can reach their socket)
        # (with no token auth here this is a hub worker or an open server: leave the header as it came)
        if self.config.token_auth:
            keep = [(k, v) for k, v in headers if k.lower() != PRINCIPAL_HEADER]
            if who:
                keep.append((PRINCIPAL_HEADER, who.encode("utf-8")))
            scope["headers"] = keep
        await self.app(scope, receive, send)

    def _check(
        self, rel: str, method: str, headers: list[tuple[bytes, bytes]]
    ) -> tuple[JSONResponse | None, str | None]:
        name = None
        inner = rel  # the path as the project's own API sees it
        if self.config.projects_root is not None:
            m = re.match(r"^/projects/([^/]+)(/.*)?$", rel)
            if m:
                name, inner = m.group(1), m.group(2) or "/"
        if self.config.locked and inner in PATH_ROUTES:
            return (
                _deny(
                    403,
                    "this server serves fixed projects; this route takes a path on the server and is disabled",
                ),
                None,
            )
        if not self.config.token_auth or rel in PUBLIC:
            return None, None
        auth = self._authenticate(headers, self.config.token_roots(name))
        if auth is None:
            return (
                _deny(
                    401,
                    "a valid bearer token is required",
                    {"WWW-Authenticate": 'Bearer realm="curioshelf"'},
                ),
                None,
            )
        need = (
            "tools"
            if inner in TOOL_PATHS
            else "project"
            if method not in READ_METHODS
            else None
        )
        if need and need not in auth["scopes"]:
            return _deny(403, f"this token lacks the {need!r} scope"), None
        return None, auth.get("principal")

    def _authenticate(
        self, headers: list[tuple[bytes, bytes]], roots: list[Path]
    ) -> dict[str, Any] | None:
        raw = next(
            (v.decode("latin-1") for k, v in headers if k.lower() == b"authorization"),
            "",
        )
        scheme, _, token = raw.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        for root in roots:
            out = self.tokens.authenticate(project_root=root, token=token.strip())
            if out.get("ok"):
                return out
        return None


def _deny(
    status: int, detail: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status, headers=headers)
