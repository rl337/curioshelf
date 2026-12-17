"""Network import/export and blob transfer (see IMPORT_FORMAT.md).

    POST /api/v1/import          body: a curioshelf-import/1 stream (YAML)   ?dry_run &continue_on_error &verify
    GET  /api/v1/export          the open project as a stream
    POST /api/v1/blobs/missing   {"digests": [...]} -> {"missing": [...]}
    PUT  /api/v1/blobs/{sha256}  raw bytes; the server checks the hash
    HEAD|GET /api/v1/blobs/{sha256}

Every call acts on the project the server has open, through the desk's own in-memory state, so an import is visible
immediately and is not overwritten by a later save.  ``file:`` references are refused: a network caller must upload the
blob and refer to it by digest, otherwise a stream could make the server read any file it has access to.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from curioshelf.assets.cas import FilesystemCas
from curioshelf.importfmt import changesets as cs
from curioshelf.kinds.repair import WRITE_LOCK
from curioshelf.importfmt import dump_stream, import_stream
from curioshelf.web.session import get_session

router = APIRouter(prefix="/api/v1")

_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_MB = 1024 * 1024
MAX_BLOB = (
    int(os.environ.get("CURIOSHELF_MAX_BLOB_MB", "256")) * _MB
)  # a blob is held in memory while it is checked
MAX_STREAM = int(os.environ.get("CURIOSHELF_MAX_STREAM_MB", "64")) * _MB
_write_lock = WRITE_LOCK  # one writer at a time (imports and repairs); they read, check and replace the whole catalogue


def _open() -> tuple[Any, Path]:
    """The desk and root of the project the server has open (409 if none)."""
    s = get_session()
    desk = s.desk
    root = desk.state.project_root or s.app.current_project_path
    if root is None:
        raise HTTPException(409, "no project open on this server")
    return desk, Path(root)


def _cas(root: Path) -> FilesystemCas:
    return FilesystemCas(root / "media" / "cas")


def _digest(value: str) -> str:
    v = value.lower()
    if not _DIGEST.match(v):
        raise HTTPException(400, "digest must be 64 lowercase hex characters (sha256)")
    return v


async def _body(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise HTTPException(413, f"body larger than {limit // _MB} MB")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise HTTPException(413, f"body larger than {limit // _MB} MB")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/import")
async def import_records(
    request: Request,
    dry_run: bool = Query(False, description="validate and report; write nothing"),
    continue_on_error: bool = Query(
        False, description="apply the valid records even if others fail"
    ),
    verify: bool = Query(
        False, description="re-hash every blob a digest points at (slow)"
    ),
    origin: Optional[str] = Query(
        None,
        description="what made this change, e.g. nightly-pipeline, web-ui, submediant",
    ),
    kind: Optional[str] = Query(
        None, description="pipeline | web-ui | agent | manual | import"
    ),
    run_id: Optional[str] = Query(
        None, description="the caller's own id for the run (a build number, a job id)"
    ),
    note: Optional[str] = Query(None, max_length=500),
    prune: bool = Query(
        False,
        description="delete entities (and cells) of the kinds in the stream that the stream does not name",
    ),
) -> JSONResponse:
    """Apply a stream.  200 with the report when it is clean, 422 with the same report when it is not."""
    desk, root = _open()
    try:
        text = (await _body(request, MAX_STREAM)).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(400, f"stream is not UTF-8: {exc}") from exc

    meta = _origin(request, text, origin, kind, run_id, note)
    csid = None if dry_run else cs.new_id()

    def adopt(kinds: Any) -> None:
        desk.state.project_kinds = kinds
        desk.kinds_store.save(root, kinds)

    def run() -> dict[str, Any]:
        with _write_lock:
            report = import_stream(
                text,
                project_root=root,
                dry_run=dry_run,
                continue_on_error=continue_on_error,
                verify=verify,
                allow_files=False,
                kinds=desk.state.project_kinds,
                save=adopt,
                changeset=csid,
                prune=prune,
            )
            out = report.as_dict()
            if report.committed and csid:
                _record(root, csid, meta, text, report)
            else:
                out["changeset"] = None
        return out

    out = await run_in_threadpool(run)
    return JSONResponse(out, status_code=200 if out["ok"] else 422)


def _origin(
    request: Request,
    text: str,
    origin: str | None,
    kind: str | None,
    run_id: str | None,
    note: str | None,
) -> dict[str, Any]:
    """Origin from the query, else from an ``origin:`` mapping in the stream header, else "unspecified"."""
    head: dict[str, Any] = {}
    try:
        import yaml

        first = next(iter(yaml.safe_load_all(text)), None)
        if isinstance(first, dict) and isinstance(first.get("origin"), dict):
            head = first["origin"]
    except Exception:  # noqa: BLE001 - the importer reports a bad stream; here it only means "no header origin"
        pass
    meta = {
        "origin": origin or head.get("name") or "unspecified",
        "kind": kind or head.get("kind") or "import",
        "run_id": run_id or head.get("run_id"),
        "note": note or head.get("note"),
    }
    if not cs.valid_label(str(meta["origin"])):
        raise HTTPException(
            400,
            "origin must be 1-128 characters: letters, digits, space and _ . : / @ + -",
        )
    if meta["kind"] not in cs.KINDS:
        raise HTTPException(400, f"kind must be one of {list(cs.KINDS)}")
    if meta["run_id"] is not None and not cs.valid_label(str(meta["run_id"])):
        raise HTTPException(
            400,
            "run_id must be 1-128 characters: letters, digits, space and _ . : / @ + -",
        )
    who = request.headers.get("x-curioshelf-principal")
    meta["principal"] = who or None
    meta["client"] = request.client.host if request.client else None
    return meta


def _record(
    root: Path, csid: str, meta: dict[str, Any], text: str, report: Any
) -> None:
    entry = {
        "id": csid,
        "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        **meta,
        "stream_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "counts": report.counts,
        "errors": len(report.errors),
        "changes": report.changes[: cs.MAX_CHANGES],
        "changes_truncated": len(report.changes) > cs.MAX_CHANGES,
    }
    cs.ChangeSetLog(root).append(entry)


@router.get("/changesets")
def list_changesets(
    origin: Optional[str] = None,
    kind: Optional[str] = None,
    run_id: Optional[str] = None,
    principal: Optional[str] = None,
    limit: int = Query(100, ge=1, le=1000),
) -> dict[str, Any]:
    """Newest first; filter by origin, kind, run_id or principal."""
    _, root = _open()
    rows = cs.ChangeSetLog(root).list(
        origin=origin, kind=kind, run_id=run_id, principal=principal, limit=limit
    )
    return {"changesets": rows}


@router.get("/changesets/{changeset}")
def get_changeset(changeset: str) -> dict[str, Any]:
    _, root = _open()
    entry = cs.ChangeSetLog(root).get(changeset)
    if entry is None:
        raise HTTPException(404, "no such change set")
    return entry


@router.get("/catalogue")
def catalogue() -> dict[str, Any]:
    """The project's catalogue for the Studio: kinds with counts, entities with their cells (no bytes)."""
    desk, root = _open()
    from curioshelf.kinds.sqlite_store import universe_id

    k = desk.state.project_kinds
    kinds, entities = [], []
    for kid, t in sorted(k.templates.items()):
        mine = [e for e in k.entities.values() if e.kind == kid]
        kinds.append(
            {
                "id": kid,
                "label": t.label,
                "count": len(mine),
                "states": [s.name for s in t.required_states],
                "complete": sum(1 for e in mine if e.is_complete(t)),
            }
        )
    for e in sorted(k.entities.values(), key=lambda x: (x.kind, x.id)):
        cells = {
            name: {
                "sha256": c.get("sha256"),
                "media": c.get("measurement") or {},
                "changeset": c.get("changeset"),
            }
            for name, c in sorted(e.states.items())
            if isinstance(c, dict) and c.get("sha256")
        }
        entities.append(
            {
                "id": e.id,
                "kind": e.kind,
                "name": e.name,
                "status": e.status,
                "cells": cells,
                "links": dict(e.metadata.get("links") or {}),
                "variants": e.variants(),
            }
        )
    return {
        "universe": universe_id(root),
        "ladder": list(k.status_ladder),
        "kinds": kinds,
        "entities": entities,
    }


@router.get("/export")
def export_records() -> Response:
    desk, _ = _open()
    with _write_lock:
        text = dump_stream(desk.state.project_kinds)
    return Response(text, media_type="text/yaml; charset=utf-8")


@router.get("/locales")
def locales() -> dict[str, Any]:
    """The locale registry with each locale's completeness (own / stale / fallback / missing against the source)."""
    from curioshelf.l10n import catalogue as L

    desk, _ = _open()
    with _write_lock:
        k = desk.state.project_kinds
        return {
            "source": L.source_locale(k),
            "locales": [
                {"id": i, **k.locales[i], "completeness": c}
                for i, c in zip(sorted(k.locales), L.completeness_all(k))
            ],
        }


@router.get("/l10n-view/{locale}")
def l10n_view(locale: str, origin: str = "", scope: str = "", q: str = "", offset: int = 0, limit: int = 200) -> dict[str, Any]:
    """The rows a person reviews for one locale (see ``catalogue.view``); ``origin``, ``scope`` and ``q`` filter them."""
    from curioshelf.l10n import catalogue as L

    desk, _ = _open()
    loc = L.normalise_locale(locale)
    with _write_lock:
        k = desk.state.project_kinds
        if loc not in k.locales:
            raise HTTPException(404, f"no locale {loc!r}")
        return L.view(k, loc, origin=origin, scope=scope, q=q, offset=offset, limit=limit)


@router.get("/l10n/{locale}")
def l10n_table(locale: str, effective: bool = False, include_stale: bool = True, work: bool = False) -> dict[str, Any]:
    """One locale as ``{key#variant: text}`` (what the host writes to its own ``l10n/<locale>.json``).

    ``effective`` fills gaps from the fallback chain; ``work`` lists what still needs translating or review instead."""
    from curioshelf.l10n import catalogue as L

    desk, _ = _open()
    loc = L.normalise_locale(locale)
    with _write_lock:
        k = desk.state.project_kinds
        if loc not in k.locales:
            raise HTTPException(404, f"no locale {loc!r}")
        if work:
            return L.completeness(k, loc)
        return {"locale": loc, "table": L.export_table(k, loc, effective=effective, include_stale=include_stale)}


@router.post("/blobs/missing")
async def blobs_missing(request: Request) -> dict[str, Any]:
    """Which of these digests is not in the store yet (so a client uploads only those)."""
    _, root = _open()
    try:
        import json

        digests = json.loads(await _body(request, MAX_STREAM))["digests"]
        if not isinstance(digests, list):
            raise TypeError
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, 'body must be {"digests": [sha256, ...]}') from exc
    cas = _cas(root)
    wanted = sorted({_digest(str(d)) for d in digests})
    return {"missing": [d for d in wanted if not cas.has(d)], "checked": len(wanted)}


@router.put("/blobs/{digest}")
async def put_blob(digest: str, request: Request) -> dict[str, Any]:
    _, root = _open()
    digest = _digest(digest)
    data = await _body(request, MAX_BLOB)
    if hashlib.sha256(data).hexdigest() != digest:
        raise HTTPException(400, "body does not hash to the digest in the URL")
    cas = _cas(root)
    created = not cas.has(digest)
    if created:
        await run_in_threadpool(cas.put, data)
    return {"digest": digest, "size": len(data), "created": created}


@router.head("/blobs/{digest}")
def head_blob(digest: str) -> Response:
    _, root = _open()
    data = _cas(root).get(_digest(digest))
    if data is None:
        return Response(status_code=404)
    return Response(status_code=200, headers={"Content-Length": str(len(data))})


@router.get("/blobs/{digest}")
def get_blob(digest: str) -> Response:
    _, root = _open()
    data = _cas(root).get(_digest(digest))
    if data is None:
        raise HTTPException(404, "no such blob")
    # the Studio shows blobs in <img>, which needs a real image type (SVG in particular); sandbox so a
    # blob opened directly can never run script
    return Response(
        data,
        media_type=_sniff(data),
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, max-age=31536000, immutable",
        },
    )


def _sniff(data: bytes) -> str:
    head = data[:512].lstrip()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:3] == b"GIF":
        return "image/gif"
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:2048]):
        return "image/svg+xml"
    if data[:4] == b"OggS":
        return "audio/ogg"
    if data[:3] == b"ID3" or data[:2] == b"\xff\xfb":
        return "audio/mpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    return "application/octet-stream"
