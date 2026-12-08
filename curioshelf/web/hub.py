"""Hosting several independent projects in one server (the "hub").

CurioShelf's core keeps process-wide state (the c23s paths, the desk), so one process can only serve one project safely.
The hub therefore runs **one worker process per project** and is only a router in front of them:

    client --https/mTLS--> hub --unix socket--> worker (curioshelf-web --project DIR --auth none) --> DIR

* ``/api/v1/projects/<name>/...`` is forwarded to that project's worker as ``/api/v1/...``: the whole existing API
  (import, export, blobs, UI endpoints) exists once per project, and projects cannot see each other.
* Workers start on first use and stop after being idle; a crashed one is started again by the next request.
* Workers listen on a unix socket in a private (0700) directory, so only the hub's user can reach them, and they run in
  fixed-project mode, so they never take a path from the network.
* ``GET /api/v1/projects`` lists projects; ``POST /api/v1/projects {"name": ...}`` creates one.

Layout on disk: ``<projects_root>/<name>/`` is a project (SQLite universes, catalogue, config); with ``files_root`` its
blob store is ``<files_root>/<name>/`` (linked in as ``media/cas``), so the big files can live on a different volume.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import sys
import tempfile
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")
HUB_DIR = ".hub"  # the hub's own admin tokens live in <projects_root>/.hub/config/api_tokens.json
STATIC_DIR = Path(__file__).resolve().parent / "static"
HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
}


def valid_name(name: str) -> bool:
    return bool(NAME_RE.match(name)) and not name.endswith(".")


def hub_root(projects_root: Path) -> Path:
    return projects_root / HUB_DIR


@dataclass
class Worker:
    name: str
    proc: asyncio.subprocess.Process
    sock: Path
    client: httpx.AsyncClient
    last_used: float = field(default_factory=time.monotonic)
    inflight: int = 0


class Hub:
    def __init__(
        self,
        projects_root: Path,
        files_root: Path | None = None,
        idle_seconds: float = 1800.0,
    ) -> None:
        self.projects_root = Path(projects_root).resolve()
        self.files_root = Path(files_root).resolve() if files_root else None
        self.idle_seconds = idle_seconds
        self.projects_root.mkdir(parents=True, exist_ok=True)
        if self.files_root:
            self.files_root.mkdir(parents=True, exist_ok=True)
        self._sockdir = Path(tempfile.mkdtemp(prefix="cs-hub-"))
        os.chmod(self._sockdir, 0o700)
        self._workers: dict[str, Worker] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    # ---- catalogue -------------------------------------------------------------------------------------------
    def project_dir(self, name: str) -> Path:
        return self.projects_root / name

    def exists(self, name: str) -> bool:
        return (
            valid_name(name) and (self.project_dir(name) / "curioshelf.json").is_file()
        )

    def names(self) -> list[str]:
        out = []
        for p in sorted(self.projects_root.iterdir()):
            if (
                p.is_dir()
                and not p.name.startswith(".")
                and valid_name(p.name)
                and (p / "curioshelf.json").is_file()
            ):
                out.append(p.name)
        return out

    def link_blobs(self, name: str) -> None:
        """Point ``<project>/media/cas`` at the project's own folder under files_root."""
        if self.files_root is None:
            return
        target = self.files_root / name
        target.mkdir(parents=True, exist_ok=True)
        media = self.project_dir(name) / "media"
        media.mkdir(parents=True, exist_ok=True)
        cas = media / "cas"
        if cas.is_symlink():
            if Path(os.readlink(cas)) == target:
                return
            raise RuntimeError(f"{cas} links to {os.readlink(cas)}, not {target}")
        if cas.exists():
            if any(cas.iterdir()):
                raise RuntimeError(
                    f"{cas} already holds blobs; move them into {target}"
                )
            cas.rmdir()
        cas.symlink_to(target)

    # ---- workers ---------------------------------------------------------------------------------------------
    def running(self) -> set[str]:
        return {n for n, w in self._workers.items() if w.proc.returncode is None}

    async def ensure(self, name: str, *, create: bool = False) -> Worker:
        if not valid_name(name):
            raise ValueError(f"bad project name {name!r}")
        lock = self._locks.setdefault(name, asyncio.Lock())
        async with lock:
            w = self._workers.get(name)
            if w and w.proc.returncode is None:
                return w
            if w:
                await w.client.aclose()
                self._workers.pop(name, None)
            if not create and not self.exists(name):
                raise FileNotFoundError(name)
            self.link_blobs(name)
            sock = self._sockdir / f"{name[:40]}-{os.getpid()}.sock"
            sock.unlink(missing_ok=True)
            args = [
                sys.executable,
                "-m",
                "curioshelf.web.server",
                "--project",
                str(self.project_dir(name)),
                "--auth",
                "none",
                "--uds",
                str(sock),
            ]
            if create:
                args.append("--create")
            # a worker is configured only by its arguments, never by the hub's CURIOSHELF_* settings (limits excepted)
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith("CURIOSHELF_") or k.startswith("CURIOSHELF_MAX_")
            }
            proc = await asyncio.create_subprocess_exec(
                *args, stdin=asyncio.subprocess.DEVNULL, env=env
            )
            client = httpx.AsyncClient(
                transport=httpx.AsyncHTTPTransport(uds=str(sock)),
                base_url="http://worker",
                timeout=httpx.Timeout(None, connect=10.0),
            )
            worker = Worker(name, proc, sock, client)
            try:
                await self._wait_ready(worker)
            except BaseException:
                await self._stop(worker)
                raise
            self._workers[name] = worker
            return worker

    async def _wait_ready(self, w: Worker, timeout: float = 60.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if w.proc.returncode is not None:
                raise RuntimeError(
                    f"worker for {w.name!r} exited with {w.proc.returncode}"
                )
            if w.sock.exists():
                with contextlib.suppress(httpx.HTTPError):
                    if (
                        await w.client.get("/api/v1/health", timeout=2.0)
                    ).status_code == 200:
                        return
            await asyncio.sleep(0.1)
        raise RuntimeError(f"worker for {w.name!r} did not start within {timeout:.0f}s")

    async def _stop(self, w: Worker) -> None:
        await w.client.aclose()
        if w.proc.returncode is None:
            w.proc.terminate()
            try:
                await asyncio.wait_for(w.proc.wait(), 10)
            except TimeoutError:
                w.proc.kill()
                await w.proc.wait()
        w.sock.unlink(missing_ok=True)

    async def create(self, name: str) -> None:
        if not valid_name(name):
            raise ValueError(
                "project names are lower-case letters, digits, '.', '_' and '-' (1-63 chars, starting with a letter or digit)"
            )
        if self.exists(name):
            raise FileExistsError(name)
        self.project_dir(name).mkdir(parents=True, exist_ok=True)
        await self.ensure(name, create=True)

    async def reap_idle(self) -> None:
        now = time.monotonic()
        for name, w in list(self._workers.items()):
            if w.proc.returncode is not None or (
                w.inflight == 0 and now - w.last_used > self.idle_seconds
            ):
                self._workers.pop(name, None)
                await self._stop(w)

    async def close(self) -> None:
        for name, w in list(self._workers.items()):
            self._workers.pop(name, None)
            await self._stop(w)
        shutil.rmtree(self._sockdir, ignore_errors=True)


def migrate_single_project(db_root: Path, files_root: Path | None, name: str) -> bool:
    """Turn a one-project layout (project at ``db_root``, blobs at ``files_root``) into hub layout.

    Moves the project into ``db_root/<name>/`` and the blobs into ``files_root/<name>/`` (renames on the same volume, so
    it is quick), and re-points ``media/cas``.  Returns False when there is nothing to migrate.  Never overwrites.
    """
    if not valid_name(name):
        raise ValueError(f"bad project name {name!r}")
    db_root = Path(db_root)
    if not (db_root / "curioshelf.json").is_file():
        return False
    target = db_root / name
    if target.exists():
        raise FileExistsError(f"{target} already exists; cannot migrate into it")
    keep = {name, HUB_DIR}
    target.mkdir()
    for entry in sorted(db_root.iterdir()):
        if entry.name not in keep:
            entry.rename(target / entry.name)
    cas = target / "media" / "cas"
    if files_root is not None:
        files_root = Path(files_root)
        blobs = files_root / name
        blobs.mkdir(exist_ok=True)
        for entry in sorted(files_root.iterdir()):
            if entry.name not in keep:
                entry.rename(blobs / entry.name)
        if cas.is_symlink():
            cas.unlink()
        elif cas.is_dir() and not any(cas.iterdir()):
            cas.rmdir()
        if not cas.exists() and not cas.is_symlink():
            cas.parent.mkdir(parents=True, exist_ok=True)
            cas.symlink_to(blobs.resolve())
    return True


CHOOSER = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>CurioShelf projects</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/static/css/app.css"></head>
<body><main style="max-width:36rem;margin:3rem auto;padding:0 1rem"><h1>CurioShelf</h1><h2>Projects</h2><ul id="list"></ul>
<form id="new" style="margin-top:1.5rem"><input id="name" placeholder="new-project-name" pattern="[a-z0-9][a-z0-9._-]*" required>
<button>Create</button></form><p id="msg" class="meta"></p></main>
<script type="module">
const KEY = "curioshelf.token";
const tok = () => { try { return localStorage.getItem(KEY) || ""; } catch { return ""; } };
async function call(method, path, body) {
  const h = {Accept: "application/json"}; if (tok()) h.Authorization = "Bearer " + tok();
  if (body) h["Content-Type"] = "application/json";
  let r = await fetch("/api/v1" + path, {method, headers: h, body: body ? JSON.stringify(body) : undefined});
  if (r.status === 401 && !tok()) { const t = prompt("Access token:"); if (t) { localStorage.setItem(KEY, t.trim()); return call(method, path, body); } }
  return r;
}
async function load() {
  const r = await call("GET", "/projects"); const ul = document.getElementById("list"); ul.replaceChildren();
  if (!r.ok) { document.getElementById("msg").textContent = "Could not list projects (" + r.status + ")"; return; }
  for (const p of (await r.json()).projects) {
    const li = document.createElement("li"), a = document.createElement("a");
    a.href = "/?project=" + encodeURIComponent(p.name); a.textContent = p.name; li.append(a, p.running ? " (running)" : "");
    ul.append(li);
  }
}
document.getElementById("new").addEventListener("submit", async (e) => {
  e.preventDefault(); const name = document.getElementById("name").value.trim();
  const r = await call("POST", "/projects", {name});
  document.getElementById("msg").textContent = r.ok ? "Created " + name : (await r.json()).detail || r.status;
  if (r.ok) load();
});
load();
</script></body></html>"""


def create_hub_app(hub: Hub) -> FastAPI:
    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async def reaper() -> None:
            while True:
                await asyncio.sleep(30)
                await hub.reap_idle()

        task = asyncio.create_task(reaper())
        try:
            yield
        finally:
            task.cancel()
            await hub.close()

    app = FastAPI(title="CurioShelf hub", version="0.1.0", lifespan=lifespan)
    app.state.hub = hub

    @app.get("/api/v1/health")
    def health() -> dict[str, object]:
        from curioshelf.web import version

        return version.health("curioshelf-hub", mode="hub", projects=len(hub.names()))

    @app.get("/api/v1/projects")
    def list_projects() -> dict:
        run = hub.running()
        return {
            "hub": True,
            "projects": [{"name": n, "running": n in run} for n in hub.names()],
        }

    @app.post("/api/v1/projects", status_code=201)
    async def create_project(request: Request) -> dict:
        try:
            name = str((await request.json()).get("name", ""))
        except Exception:
            raise HTTPException(
                422, 'body must be JSON like {"name": "my-project"}'
            ) from None
        try:
            await hub.create(name)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        except FileExistsError:
            raise HTTPException(409, f"project {name!r} already exists") from None
        except RuntimeError as e:
            raise HTTPException(500, str(e)) from None
        return {"name": name, "created": True}

    @app.get("/api/v1/projects/{name}")
    def project_info(name: str) -> dict:
        if not hub.exists(name):
            raise HTTPException(404, f"no project {name!r}")
        return {"name": name, "running": name in hub.running()}

    @app.api_route(
        "/api/v1/projects/{name}/{rest:path}",
        methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"],
        response_model=None,
    )
    async def proxy(
        name: str, rest: str, request: Request
    ) -> StreamingResponse | JSONResponse:
        if not hub.exists(name):
            return JSONResponse({"detail": f"no project {name!r}"}, status_code=404)
        try:
            w = await hub.ensure(name)
        except (RuntimeError, OSError) as e:
            return JSONResponse(
                {"detail": f"project {name!r} could not be started: {e}"},
                status_code=503,
            )
        w.inflight += 1
        w.last_used = time.monotonic()
        try:
            headers = {
                k: v
                for k, v in request.headers.items()
                if k.lower() not in HOP and k.lower() != "authorization"
            }
            body = (
                request.stream()
                if request.method in {"POST", "PUT", "PATCH", "DELETE"}
                else None
            )
            req = w.client.build_request(
                request.method,
                f"/api/v1/{rest}",
                params=request.query_params,
                headers=headers,
                content=body,
            )
            resp = await w.client.send(req, stream=True)
        except BaseException:
            w.inflight -= 1
            raise

        async def done() -> None:
            await resp.aclose()
            w.inflight -= 1
            w.last_used = time.monotonic()

        out = {k: v for k, v in resp.headers.items() if k.lower() not in HOP}
        return StreamingResponse(
            resp.aiter_raw(),
            status_code=resp.status_code,
            headers=out,
            background=BackgroundTask(done),
        )

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/", response_model=None)
        def index(project: str | None = None) -> FileResponse | HTMLResponse:
            if not project:
                return HTMLResponse(CHOOSER)
            return FileResponse(STATIC_DIR / "index.html")

        @app.get("/projects", response_class=HTMLResponse)
        def chooser() -> str:
            return CHOOSER

    return app
