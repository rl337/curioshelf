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

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from curioshelf.host.tokens import DefaultTokenService

PREFIX = "/api/v1"
PUBLIC = {"/health"}
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
TOOL_PATHS = {"/tools/execute"}
# routes that take a path on the server's own disk
PATH_ROUTES = {
    "/project/create",
    "/project/open",
    "/project/close",
    "/sources/import",
    "/cms/media-add",
}


@dataclass
class ServerConfig:
    project: Path | None = None
    token_auth: bool = False

    @property
    def locked(self) -> bool:
        return self.project is not None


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
        denied = self._check(rel, scope["method"], scope.get("headers") or [])
        if denied is not None:
            return await denied(scope, receive, send)
        await self.app(scope, receive, send)

    def _check(
        self, rel: str, method: str, headers: list[tuple[bytes, bytes]]
    ) -> JSONResponse | None:
        if self.config.locked and rel in PATH_ROUTES:
            return _deny(
                403,
                "this server serves one fixed project; this route takes a path on the server and is disabled",
            )
        if not self.config.token_auth or rel in PUBLIC:
            return None
        auth = self._authenticate(headers)
        if auth is None:
            return _deny(
                401,
                "a valid bearer token is required",
                {"WWW-Authenticate": 'Bearer realm="curioshelf"'},
            )
        need = (
            "tools"
            if rel in TOOL_PATHS
            else "project"
            if method not in READ_METHODS
            else None
        )
        if need and need not in auth["scopes"]:
            return _deny(403, f"this token lacks the {need!r} scope")
        return None

    def _authenticate(
        self, headers: list[tuple[bytes, bytes]]
    ) -> dict[str, Any] | None:
        raw = next(
            (v.decode("latin-1") for k, v in headers if k.lower() == b"authorization"),
            "",
        )
        scheme, _, token = raw.partition(" ")
        if (
            scheme.lower() != "bearer"
            or not token.strip()
            or self.config.project is None
        ):
            return None
        out = self.tokens.authenticate(
            project_root=self.config.project, token=token.strip()
        )
        return out if out.get("ok") else None


def _deny(
    status: int, detail: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status, headers=headers)
