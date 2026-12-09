"""REST routes for CurioShelf web UI (instrumentable)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query, Request

from curioshelf.models import ObjectSlice
from curioshelf.web import version as web_version
from curioshelf.web.schemas import (
    CmsLs,
    CmsMediaAdd,
    CmsOp,
    CmsOpen,
    CmsOpenRun,
    CmsShow,
    ObjectCreate,
    ProjectCreate,
    ProjectOpen,
    SliceCreate,
    SourceImport,
    StudioDo,
    TemplateAssign,
    TemplateCreate,
    ToolExecute,
)
from curioshelf.web.session import get_session

api = APIRouter(prefix="/api/v1")


def _ok(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("ok") is False:
        raise HTTPException(status_code=400, detail=payload.get("error") or payload)
    return payload


@api.get("/health")
def health() -> dict[str, object]:
    return web_version.health("curioshelf-web", mode="project")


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


def _repo_root(requested: Optional[str]) -> Optional[Path]:
    """The folder universes live under: the project itself on a fixed/hosted server (a client-sent path is ignored)."""
    s = get_session()
    if s.fixed_project is not None:
        return s.fixed_project
    return Path(requested) if requested else None


@api.post("/cms/open")
def cms_open(body: CmsOpen, request: Request) -> dict[str, Any]:
    s = get_session()
    root = _repo_root(body.repo_root)
    who = request.headers.get("x-curioshelf-principal") or body.principal
    if s.fixed_project is not None:
        from curioshelf.kinds.sqlite_store import list_universes

        if body.universe not in list_universes(s.fixed_project):
            raise HTTPException(404, f"no universe {body.universe!r} in this project")
    ok = s.app.open_cms_universe(body.universe, repo_root=root, principal=who)
    return _ok({"ok": ok, **s.status()})


@api.post("/cms/open-run")
def cms_open_run(body: CmsOpenRun) -> dict[str, Any]:
    s = get_session()
    root = _repo_root(body.repo_root)
    ok = s.app.open_cms_run(body.run_id, repo_root=root, principal=body.principal)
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
    """List universes: the sqlite files in the project's ``c23s/universes`` (or, for a folder opened by hand, the FOLK layout)."""
    s0 = get_session()
    if s0.fixed_project is not None or (
        repo_root is None and s0.app.current_project_path is not None
    ):
        from curioshelf.kinds.sqlite_store import list_universes

        proj = s0.fixed_project or Path(s0.app.current_project_path)
        # relative on purpose: a hosted client has no use for the server's directory layout
        return {"universes": list_universes(proj), "path": "c23s/universes", "repo_root": proj.name}
    root = Path(repo_root) if repo_root else None
    if root is None:
        s = get_session()
        root = s.app.current_project_path
        cms = getattr(s.app, "_cms_session", None)
        if root is None and cms is not None:
            root = cms.repo_root
    if root is None:
        raise HTTPException(400, "repo_root required when no project loaded")
    uni = root / "production" / "c23s" / "universes"
    if not uni.is_dir():
        # also accept project-local c23s/universes
        uni = root / "c23s" / "universes"
    ids = sorted(p.stem for p in uni.glob("*.sqlite")) if uni.is_dir() else []
    return {"universes": ids, "path": str(uni), "repo_root": str(root)}


@api.get("/cms/entities")
def cms_entities(
    rev: str = Query("main"),
    kind: Optional[str] = Query(None, description="agent|place|thing|…"),
    include_checkout: bool = Query(True),
) -> dict[str, Any]:
    from curioshelf.web.graph import list_entity_nodes

    return list_entity_nodes(
        get_session(), rev=rev, kind=kind, include_checkout=include_checkout
    )


@api.get("/cms/entities/{entity_id:path}")
def cms_entity_get(
    entity_id: str,
    rev: str = Query("main"),
) -> dict[str, Any]:
    from curioshelf.web.graph import get_entity_node

    data = get_entity_node(get_session(), entity_id, rev=rev)
    if not data.get("ok"):
        raise HTTPException(400, data.get("error") or "failed")
    return data


@api.get("/cms/refs")
def cms_refs(
    kind: Optional[str] = Query(None),
    all: bool = Query(False, description="Include non-active refs"),
) -> dict[str, Any]:
    from curioshelf.web.graph import list_refs

    return list_refs(get_session(), kind=kind, all_status=all)


@api.get("/cms/work-areas")
def cms_work_areas() -> dict[str, Any]:
    from curioshelf.web.graph import list_work_areas

    return list_work_areas(get_session())


@api.get("/cms/runs")
def cms_runs(
    repo_root: Optional[str] = Query(None),
) -> dict[str, Any]:
    from curioshelf.web.graph import list_runs

    root = Path(repo_root) if repo_root else None
    return list_runs(get_session(), repo_root=root)


# --- Studio desk (UI actions; harness + browser) -------------------------------


@api.get("/studio/observe")
def studio_observe() -> dict[str, Any]:
    """Chrome snapshot — same payload StudioHarness.observe() returns."""
    return get_session().desk.observe()


@api.get("/studio/verbs")
def studio_verbs() -> dict[str, Any]:
    desk = get_session().desk
    return {"verbs": sorted(desk._verbs().keys()), "tools": list(desk.observe()["tools"])}


# What a client may do through /studio/do on a server fixed to a project: browse and select inside it.  Anything that
# takes a path on the server, runs code, or opens another project is not on the list.
FIXED_VERBS = {
    "open_universe",
    "close_universe",
    "list_universes",
    "show_tool",
    "select_structure",
    "filter_list",
    "open_document",
    "walk",
    "collapse_document",
    "collapse_list",
    "search",
    "set_rev",
    "list_refs",
    "list_work_areas",
    "refresh",
    "query_completeness",
    "open_facet",
    "list_tools",
    # repairs: reshape the catalogue (objects, variants, links); they never touch a path or run code
    "merge_into_object",
    "split_variant",
    "rename_variant",
    "move_variant",
    "link_entities",
    "unlink_entities",
}


REPAIR_VERBS = {
    "merge_into_object",
    "split_variant",
    "rename_variant",
    "move_variant",
    "link_entities",
    "unlink_entities",
}


@api.post("/studio/do")
def studio_do(body: StudioDo, request: Request) -> dict[str, Any]:
    """Execute one studio verb (open_universe, select_structure, open_document, …)."""
    s = get_session()
    params = dict(body.params)
    if s.fixed_project is not None:
        if body.verb not in FIXED_VERBS:
            raise HTTPException(
                403, f"the {body.verb!r} verb is not available on a server fixed to a project"
            )
        if body.verb == "open_universe":
            from curioshelf.kinds.sqlite_store import list_universes

            if params.get("universe") not in list_universes(s.fixed_project):
                raise HTTPException(404, f"no universe {params.get('universe')!r} in this project")
            params["repo_root"] = str(s.fixed_project)
            params["principal"] = request.headers.get("x-curioshelf-principal") or "studio"
    if body.verb in REPAIR_VERBS:
        params["principal"] = request.headers.get("x-curioshelf-principal") or None
        params["client"] = request.client.host if request.client else None
    result = s.desk.do(body.verb, **params)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result)
    return result


# --- Product tools (sprites, …) -----------------------------------------------


@api.get("/tools")
def tools_list(group: Optional[str] = Query(None)) -> dict[str, Any]:
    from curioshelf.tools import list_tools

    tools = list_tools(group=group)
    return {"tools": tools, "count": len(tools)}


@api.post("/tools/execute")
def tools_execute(body: ToolExecute) -> dict[str, Any]:
    from curioshelf.tools import execute

    result = execute(body.name, body.params)
    if not result.ok:
        raise HTTPException(
            status_code=400,
            detail={
                "ok": False,
                "code": result.code,
                "data": result.data,
                "stderr": result.stderr,
            },
        )
    return {
        "ok": True,
        "code": result.code,
        "data": result.data,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "tool": body.name,
    }
