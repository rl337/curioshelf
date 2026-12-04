"""Studio desk — UI actions without a browser.

Mirrors the Sanity-like CurioShelf Studio chrome (``static/js/app.js``). The browser
calls the same verbs via HTTP; ``StudioHarness`` calls them in-process. Acceptance
stories assert on ``observe()``, never on DOM selectors.

Pattern inspired by MechaHarness ``CliInstrumentor`` + CurioShelf ``CmsHarness``:
one product action surface, shared by host UI and tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from curioshelf.web import graph

# Must stay aligned with curioshelf/web/static/js/app.js STRUCTURE.
STRUCTURE: list[dict[str, Any]] = [
    {
        "section": "Checkout",
        "items": [
            {"id": "all", "label": "All entities", "kind": None},
            {"id": "character", "label": "Characters", "kind": "character"},
            {"id": "setting", "label": "Settings", "kind": "setting"},
            {"id": "prop", "label": "Props", "kind": "prop"},
            {"id": "group", "label": "Groups", "kind": "group"},
        ],
    },
    {
        "section": "VCS records",
        "items": [
            {"id": "agent", "label": "Agents", "kind": "agent"},
            {"id": "place", "label": "Places", "kind": "place"},
            {"id": "thing", "label": "Things", "kind": "thing"},
            {"id": "look", "label": "Looks", "kind": "look"},
            {"id": "concept", "label": "Concepts", "kind": "concept"},
            {"id": "collective", "label": "Collectives", "kind": "collective"},
            {"id": "media", "label": "Media", "kind": "media"},
            {"id": "source", "label": "Sources", "kind": "source"},
        ],
    },
]

TOOLS = ("structure", "media", "runs", "editorial", "interactive", "ops")


def structure_item(structure_id: str) -> dict[str, Any]:
    for group in STRUCTURE:
        for item in group["items"]:
            if item["id"] == structure_id:
                return item
    return STRUCTURE[0]["items"][0]


@dataclass
class StudioState:
    tool: str = "structure"
    structure_id: str = "all"
    list_filter: str = ""
    selected_id: str | None = None
    trail: list[dict[str, Any]] = field(default_factory=list)
    rev: str = "main"
    list_open: bool = False
    document_open: bool = False
    documents: list[dict[str, Any]] = field(default_factory=list)
    document: dict[str, Any] | None = None
    runs: dict[str, Any] | None = None
    last_error: str | None = None
    log: list[str] = field(default_factory=list)


class StudioDesk:
    """Stateful studio chrome + verbs over a ``WebSession``."""

    def __init__(self, session: Any) -> None:
        self.session = session
        self.state = StudioState()

    # --- dispatch -------------------------------------------------------------

    def do(self, verb: str, **params: Any) -> dict[str, Any]:
        """Run one studio verb; returns a result dict with ``ok`` and observation bits."""
        fn = self._verbs().get(verb)
        if fn is None:
            return {"ok": False, "error": f"unknown verb {verb!r}", "verb": verb}
        try:
            out = fn(**params)
        except Exception as exc:  # noqa: BLE001 — surface as observation, like CMS Result
            self.state.last_error = str(exc)
            self.state.log.append(f"{verb} → error")
            return {"ok": False, "error": str(exc), "verb": verb, "observe": self.observe()}
        if not isinstance(out, dict):
            out = {"ok": True, "data": out}
        out.setdefault("ok", True)
        out.setdefault("verb", verb)
        self.state.last_error = None if out.get("ok") else out.get("error")
        self.state.log.append(f"{verb} → {0 if out.get('ok') else 1}")
        out["observe"] = self.observe()
        return out

    def _verbs(self) -> dict[str, Callable[..., dict[str, Any]]]:
        return {
            "open_universe": self.open_universe,
            "close_universe": self.close_universe,
            "open_run": self.open_run,
            "list_universes": self.list_universes,
            "show_tool": self.show_tool,
            "select_structure": self.select_structure,
            "filter_list": self.filter_list,
            "open_document": self.open_document,
            "walk": self.walk,
            "collapse_document": self.collapse_document,
            "collapse_list": self.collapse_list,
            "search": self.search,
            "reload_runs": self.reload_runs,
            "set_rev": self.set_rev,
            "ops_ls": self.ops_ls,
            "ops_show": self.ops_show,
            "ops_execute": self.ops_execute,
            "list_refs": self.list_refs,
            "list_work_areas": self.list_work_areas,
            "create_project": self.create_project,
            "open_project": self.open_project,
            "list_tools": self.list_tools,
            "run_tool": self.run_tool,
            "refresh": self.refresh,
        }

    def observe(self) -> dict[str, Any]:
        """Structured chrome snapshot for acceptance asserts (no DOM)."""
        st = self.state
        item = structure_item(st.structure_id)
        cms = graph.cms_info(self.session)
        docs = self._filtered_documents()
        return {
            "tool": st.tool,
            "tools": list(TOOLS),
            "structure_id": st.structure_id,
            "structure_label": item["label"],
            "structure_kind": item["kind"],
            "structure_catalog": STRUCTURE,
            "list_open": st.list_open,
            "list_filter": st.list_filter,
            "list_count": len(docs),
            "document_ids": [d.get("id") for d in docs],
            "document_names": [d.get("name") for d in docs],
            "document_open": st.document_open,
            "selected_id": st.selected_id,
            "trail": list(st.trail),
            "rev": st.rev,
            "cms": cms,
            "cms_open": bool(cms.get("open")),
            "workspace_title": (
                (cms.get("run_id") or cms.get("universe") or "CurioShelf")
                if cms.get("open")
                else "CurioShelf"
            ),
            "principal": cms.get("principal"),
            "document": self._document_summary(st.document),
            "runs_summary": (st.runs or {}).get("counts") if st.runs else None,
            "tool_names": self._tool_names(),
            "last_error": st.last_error,
            "log": list(st.log),
        }

    # --- verbs ----------------------------------------------------------------

    def open_universe(
        self,
        *,
        universe: str,
        repo_root: str | Path | None = None,
        principal: str = "rafe.eggleston",
    ) -> dict[str, Any]:
        root = Path(repo_root) if repo_root else None
        ok = self.session.app.open_cms_universe(
            universe, repo_root=root, principal=principal
        )
        if not ok:
            return {"ok": False, "error": f"failed to open universe {universe}"}
        self.state.tool = "structure"
        return self.select_structure(structure_id="all")

    def close_universe(self) -> dict[str, Any]:
        self.session.app.close_cms_universe()
        self.state = StudioState(rev=self.state.rev, log=self.state.log)
        return {"ok": True}

    def open_run(
        self,
        *,
        run_id: str,
        repo_root: str | Path | None = None,
        principal: str = "rafe.eggleston",
    ) -> dict[str, Any]:
        root = Path(repo_root) if repo_root else None
        ok = self.session.app.open_cms_run(run_id, repo_root=root, principal=principal)
        if not ok:
            return {"ok": False, "error": f"failed to open run {run_id}"}
        self.state.tool = "structure"
        return self.select_structure(structure_id="all")

    def list_universes(self, *, repo_root: str | Path | None = None) -> dict[str, Any]:
        root = Path(repo_root) if repo_root else None
        if root is None:
            root = self.session.app.current_project_path
            cms = getattr(self.session.app, "_cms_session", None)
            if root is None and cms is not None:
                root = cms.repo_root
        if root is None:
            return {"ok": False, "error": "repo_root required", "universes": []}
        uni = Path(root) / "production" / "c23s" / "universes"
        if not uni.is_dir():
            uni = Path(root) / "c23s" / "universes"
        ids = sorted(p.stem for p in uni.glob("*.sqlite")) if uni.is_dir() else []
        return {"ok": True, "universes": ids, "path": str(uni), "repo_root": str(root)}

    def show_tool(self, *, tool: str) -> dict[str, Any]:
        if tool not in TOOLS:
            return {"ok": False, "error": f"unknown tool {tool!r}"}
        self.state.tool = tool
        if tool == "runs":
            return self.reload_runs()
        return {"ok": True, "tool": tool}

    def select_structure(self, *, structure_id: str) -> dict[str, Any]:
        item = structure_item(structure_id)
        self.state.structure_id = item["id"]
        self.state.selected_id = None
        self.state.trail = []
        self.state.document = None
        self.state.document_open = False
        self.state.list_open = True
        return self._load_documents(kind=item["kind"])

    def filter_list(self, *, query: str = "") -> dict[str, Any]:
        self.state.list_filter = query or ""
        return {"ok": True, "list_count": len(self._filtered_documents())}

    def open_document(self, *, entity_id: str, reset: bool = True) -> dict[str, Any]:
        data = graph.get_entity_node(self.session, entity_id, rev=self.state.rev)
        if not data.get("ok"):
            return {"ok": False, "error": data.get("error") or "could not load entity"}
        step = {
            "id": data.get("local_id") or data.get("id"),
            "name": data.get("name"),
            "kind": data.get("kind"),
        }
        if reset:
            self.state.trail = [step]
        else:
            last = self.state.trail[-1] if self.state.trail else None
            if not last or last.get("id") != step["id"]:
                self.state.trail.append(step)
        self.state.selected_id = data.get("id") or entity_id
        self.state.document = data
        self.state.document_open = True
        self.state.list_open = True
        return {"ok": True, "document": self._document_summary(data)}

    def walk(self, *, entity_id: str) -> dict[str, Any]:
        """Follow a walkable neighbor (same as clicking an edge target)."""
        return self.open_document(entity_id=entity_id, reset=False)

    def collapse_document(self) -> dict[str, Any]:
        self.state.document_open = False
        self.state.selected_id = None
        self.state.document = None
        return {"ok": True}

    def collapse_list(self) -> dict[str, Any]:
        self.state.list_open = False
        self.state.document_open = False
        self.state.selected_id = None
        self.state.document = None
        return {"ok": True}

    def search(self, *, query: str) -> dict[str, Any]:
        q = (query or "").strip().lower()
        hits = []
        if q:
            for e in self.state.documents:
                hay = f"{e.get('name') or ''} {e.get('id') or ''} {e.get('kind') or ''}".lower()
                if q in hay:
                    hits.append(
                        {
                            "id": e.get("id"),
                            "name": e.get("name"),
                            "kind": e.get("kind"),
                        }
                    )
        return {"ok": True, "hits": hits[:40], "query": query}

    def reload_runs(self, *, repo_root: str | Path | None = None) -> dict[str, Any]:
        root = Path(repo_root) if repo_root else None
        data = graph.list_runs(self.session, repo_root=root)
        self.state.runs = data
        return {"ok": bool(data.get("ok", True)), "runs": data}

    def set_rev(self, *, rev: str = "main") -> dict[str, Any]:
        self.state.rev = rev or "main"
        if self.state.list_open:
            return self.select_structure(structure_id=self.state.structure_id)
        return {"ok": True, "rev": self.state.rev}

    def ops_ls(self, *, rev: str = "main", type: str | None = None) -> dict[str, Any]:
        if not self.session.app.is_cms_open():
            return {"ok": False, "error": "CMS not open"}
        records = self.session.app.cms_ls(rev, type=type)
        return {"ok": True, "rev": rev, "records": records}

    def ops_show(
        self, *, rev: str = "main", record_id: str, aspect: str | None = None
    ) -> dict[str, Any]:
        if not self.session.app.is_cms_open():
            return {"ok": False, "error": "CMS not open"}
        data = self.session.app.cms_show(rev, record_id, aspect=aspect)
        return {"ok": True, "data": data}

    def ops_execute(self, *, name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        cms = getattr(self.session.app, "_cms_session", None)
        if cms is None:
            return {"ok": False, "error": "CMS not open"}
        result = cms.run(name, **(params or {}))
        return {
            "ok": result.ok,
            "code": result.code,
            "data": result.data,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }

    def list_refs(
        self, *, kind: str | None = None, all: bool = False
    ) -> dict[str, Any]:
        data = graph.list_refs(self.session, kind=kind, all_status=all)
        return {"ok": bool(data.get("ok")), **data}

    def list_work_areas(self) -> dict[str, Any]:
        data = graph.list_work_areas(self.session)
        return {"ok": bool(data.get("ok")), **data}

    def create_project(
        self,
        *,
        name: str,
        path: str | None = None,
        mode: str = "both",
        author: str = "",
        description: str = "",
        universe_id: str | None = None,
    ) -> dict[str, Any]:
        out = self.session.create_project(
            name,
            path=path,
            author=author,
            description=description,
            mode=mode,
            universe_id=universe_id,
        )
        return {"ok": bool(out.get("ok")), **out}

    def open_project(self, *, path: str) -> dict[str, Any]:
        out = self.session.load_project(path)
        return {"ok": bool(out.get("ok")), **out}

    def list_tools(self, *, group: str | None = None) -> dict[str, Any]:
        from curioshelf.tools import list_tools as _list

        tools = _list(group=group)
        return {"ok": True, "tools": tools, "count": len(tools)}

    def run_tool(
        self, *, name: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Run a registered CurioShelf tool (sprites.*, …)."""
        from curioshelf.tools import execute as _execute

        result = _execute(name, params or {})
        return {
            "ok": result.ok,
            "code": result.code,
            "data": result.data,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "tool": name,
        }

    def refresh(self) -> dict[str, Any]:
        if self.state.list_open and self.session.app.is_cms_open():
            self._load_documents(kind=structure_item(self.state.structure_id)["kind"])
        if self.state.selected_id:
            self.open_document(entity_id=self.state.selected_id, reset=False)
        return {"ok": True, "status": self.session.status()}

    # --- internals ------------------------------------------------------------

    @staticmethod
    def _tool_names() -> list[str]:
        try:
            from curioshelf.tools import TOOLS

            return sorted(TOOLS)
        except Exception:  # noqa: BLE001
            return []

    def _load_documents(self, *, kind: str | None) -> dict[str, Any]:
        data = graph.list_entity_nodes(
            self.session, rev=self.state.rev, kind=kind, include_checkout=True
        )
        if not data.get("ok"):
            self.state.documents = []
            return {
                "ok": False,
                "error": data.get("error") or "CMS not open",
                "counts": data.get("counts"),
            }
        self.state.documents = list(data.get("entities") or [])
        return {
            "ok": True,
            "counts": data.get("counts"),
            "list_count": len(self._filtered_documents()),
        }

    def _filtered_documents(self) -> list[dict[str, Any]]:
        q = self.state.list_filter.strip().lower()
        if not q:
            return list(self.state.documents)
        out = []
        for e in self.state.documents:
            hay = (
                f"{e.get('name') or ''} {e.get('id') or ''} "
                f"{e.get('kind') or ''} {e.get('local_id') or ''}"
            ).lower()
            if q in hay:
                out.append(e)
        return out

    @staticmethod
    def _document_summary(doc: dict[str, Any] | None) -> dict[str, Any] | None:
        if not doc:
            return None
        totals = doc.get("edge_totals") or {}
        return {
            "id": doc.get("id") or doc.get("local_id"),
            "name": doc.get("name"),
            "kind": doc.get("kind"),
            "origin": doc.get("origin"),
            "edge_totals": totals,
            "attribute_labels": [a.get("label") for a in (doc.get("attributes") or [])],
            "state_count": len(doc.get("states") or []),
            "outgoing_relations": [g.get("relation") for g in (doc.get("outgoing") or [])],
            "incoming_relations": [g.get("relation") for g in (doc.get("incoming") or [])],
            "walkable_out": [
                e["neighbor"]["id"]
                for g in (doc.get("outgoing") or [])
                for e in (g.get("edges") or [])
                if (e.get("neighbor") or {}).get("walkable")
            ],
            "walkable_in": [
                e["neighbor"]["id"]
                for g in (doc.get("incoming") or [])
                for e in (g.get("edges") or [])
                if (e.get("neighbor") or {}).get("walkable")
            ],
        }
