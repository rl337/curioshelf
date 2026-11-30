"""REST routes for CurioShelf web UI (instrumentable)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query

from curioshelf.models import ObjectSlice
from curioshelf.web.schemas import (
    CmsLs,
    CmsMediaAdd,
    CmsOp,
    CmsOpen,
    CmsShow,
    ObjectCreate,
    ProjectCreate,
    ProjectOpen,
    SliceCreate,
    SourceImport,
    TemplateAssign,
    TemplateCreate,
)
from curioshelf.web.session import get_session

api = APIRouter(prefix="/api/v1")


def _ok(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("ok") is False:
        raise HTTPException(status_code=400, detail=payload.get("error") or payload)
    return payload


@api.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "curioshelf-web"}


@api.get("/status")
def status() -> dict[str, Any]:
    return get_session().status()


# --- project ------------------------------------------------------------------


@api.post("/project/create")
def project_create(body: ProjectCreate) -> dict[str, Any]:
    return _ok(
        get_session().create_project(
            body.name,
            path=body.path,
            author=body.author,
            description=body.description,
            mode=body.mode,
            universe_id=body.universe_id,
        )
    )


@api.post("/project/open")
def project_open(body: ProjectOpen) -> dict[str, Any]:
    return _ok(get_session().load_project(body.path))


@api.post("/project/save")
def project_save() -> dict[str, Any]:
    s = get_session()
    ok = s.app.save_project()
    return _ok({"ok": ok, **s.status()})


@api.post("/project/close")
def project_close() -> dict[str, Any]:
    s = get_session()
    ok = s.app.close_project()
    return {"ok": ok, **s.status()}


# --- assets -------------------------------------------------------------------


@api.get("/sources")
def list_sources() -> dict[str, Any]:
    s = get_session()
    return {"sources": s.sources(), **s.status()}


@api.post("/sources/import")
def import_source(body: SourceImport) -> dict[str, Any]:
    s = get_session()
    ok = s.app.import_source(Path(body.file_path))
    return _ok({"ok": ok, "sources": s.sources(), **s.status()})


@api.get("/objects")
def list_objects() -> dict[str, Any]:
    s = get_session()
    return {"objects": s.objects(), **s.status()}


@api.post("/objects")
def create_object(body: ObjectCreate) -> dict[str, Any]:
    s = get_session()
    ok = s.app.create_object(body.name, body.source_id)
    if ok and body.template_name and s.app.asset_manager:
        # assign to the object we just created (last matching name)
        for obj in reversed(list(s.app.asset_manager.objects.values())):
            if obj.name == body.name:
                s.assign_template(obj.id, body.template_name)
                break
    return _ok({"ok": ok, "objects": s.objects(), **s.status()})


@api.post("/objects/assign-template")
def assign_template(body: TemplateAssign) -> dict[str, Any]:
    return _ok(get_session().assign_template(body.object_id, body.template_name))


@api.post("/objects/slices")
def create_slice(body: SliceCreate) -> dict[str, Any]:
    s = get_session()
    if not s.app.asset_manager:
        raise HTTPException(400, "no project loaded")
    obj = s.app.asset_manager.objects.get(body.object_id)
    if not obj:
        raise HTTPException(404, f"unknown object {body.object_id}")
    if body.source_id not in s.app.asset_manager.sources:
        raise HTTPException(404, f"unknown source {body.source_id}")
    slice_obj = ObjectSlice(
        name=body.view_name,
        source_id=body.source_id,
        x=body.x,
        y=body.y,
        width=body.width,
        height=body.height,
        layer=body.layer,
    )
    # replace existing slice for this view (1:1 correspondence)
    obj.slices = [sl for sl in obj.slices if sl.name != body.view_name]
    obj.slices.append(slice_obj)
    src = s.app.asset_manager.sources[body.source_id]
    src.slices = [sl for sl in src.slices if not (sl.name == body.view_name)]
    src.slices.append(slice_obj)
    return {"ok": True, "objects": s.objects(), "sources": s.sources()}


@api.get("/templates")
def list_templates() -> dict[str, Any]:
    s = get_session()
    return {"templates": s.templates(), **s.status()}


@api.post("/templates")
def create_template(body: TemplateCreate) -> dict[str, Any]:
    return _ok(
        get_session().create_template(
            body.name,
            description=body.description,
            required_views=body.required_views,
        )
    )


# --- CMS ----------------------------------------------------------------------


@api.post("/cms/open")
def cms_open(body: CmsOpen) -> dict[str, Any]:
    s = get_session()
    root = Path(body.repo_root) if body.repo_root else None
    ok = s.app.open_cms_universe(body.universe, repo_root=root, principal=body.principal)
    return _ok({"ok": ok, **s.status()})


@api.post("/cms/close")
def cms_close() -> dict[str, Any]:
    s = get_session()
    ok = s.app.close_cms_universe()
    return {"ok": ok, **s.status()}


@api.post("/cms/ls")
def cms_ls(body: CmsLs) -> dict[str, Any]:
    s = get_session()
    if not s.app.is_cms_open():
        raise HTTPException(400, "CMS not open")
    records = s.app.cms_ls(body.rev, type=body.type)
    return {"ok": True, "rev": body.rev, "records": records}


@api.post("/cms/show")
def cms_show(body: CmsShow) -> dict[str, Any]:
    s = get_session()
    if not s.app.is_cms_open():
        raise HTTPException(400, "CMS not open")
    data = s.app.cms_show(body.rev, body.record_id, aspect=body.aspect)
    return {"ok": True, "data": data}


@api.post("/cms/media-add")
def cms_media_add(body: CmsMediaAdd) -> dict[str, Any]:
    s = get_session()
    if not s.app.is_cms_open():
        raise HTTPException(400, "CMS not open")
    ok = s.app.cms_media_add(
        body.branch,
        body.record_id,
        Path(body.file_path),
        mime=body.mime,
        role=body.role,
        subject=body.subject,
        message=body.message,
    )
    return _ok({"ok": ok, **s.status()})


@api.get("/cms/ops")
def cms_ops() -> dict[str, Any]:
    from curioshelf.cms.spec import OPS

    return {
        "ops": [
            {
                "name": name,
                "help": op.help,
                "writes": op.writes,
                "args": [
                    {
                        "name": a.name,
                        "positional": a.positional,
                        "type": a.type.__name__,
                        "help": a.help,
                    }
                    for a in op.args
                ],
            }
            for name, op in sorted(OPS.items())
        ]
    }


@api.post("/cms/execute")
def cms_execute(body: CmsOp) -> dict[str, Any]:
    """Run any registered CMS op (instrumentation / agent surface)."""
    s = get_session()
    if not s.app.is_cms_open() or s.app._cms_session is None:  # noqa: SLF001
        raise HTTPException(400, "CMS not open")
    result = s.app._cms_session.run(body.name, **body.params)  # noqa: SLF001
    return {
        "ok": result.ok,
        "code": result.code,
        "data": result.data,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


@api.get("/cms/universes")
def cms_universes(
    repo_root: Optional[str] = Query(None, description="Host repo root"),
) -> dict[str, Any]:
    """List universe sqlite files under production/c23s/universes."""
    root = Path(repo_root) if repo_root else None
    if root is None:
        s = get_session()
        root = s.app.current_project_path
    if root is None:
        raise HTTPException(400, "repo_root required when no project loaded")
    uni = root / "production" / "c23s" / "universes"
    if not uni.is_dir():
        # also accept project-local c23s/universes
        uni = root / "c23s" / "universes"
    ids = sorted(p.stem for p in uni.glob("*.sqlite")) if uni.is_dir() else []
    return {"universes": ids, "path": str(uni)}
