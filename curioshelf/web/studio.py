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

from curioshelf.kinds.completeness import CompletenessService
from curioshelf.kinds.store import ProjectKindsStore
from curioshelf.project_kinds import ProjectKinds, load_kinds_file
from curioshelf.web import graph

# Must stay aligned with curioshelf/web/static/js/app.js STRUCTURE (base story kinds).
BASE_STRUCTURE: list[dict[str, Any]] = [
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

# Back-compat alias — static catalog without project kinds.
STRUCTURE = BASE_STRUCTURE

TOOLS = ("structure", "media", "runs", "editorial", "interactive", "ops")


def structure_item(
    structure_id: str, catalog: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    groups = catalog if catalog is not None else BASE_STRUCTURE
    for group in groups:
        for item in group["items"]:
            if item["id"] == structure_id:
                return item
    return groups[0]["items"][0]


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
    project_kinds: ProjectKinds = field(default_factory=ProjectKinds)
    project_root: Path | None = None
    active_facet: str | None = None
    empty_next_action: str | None = None
    last_error: str | None = None
    log: list[str] = field(default_factory=list)


class StudioDesk:
    """Stateful studio chrome + verbs over a ``WebSession``.

    Construct via ``curioshelf.di.inject_studio_desk(session)`` so
    ``ProjectKindsStore`` and ``CompletenessService`` are injected — do not
    new-up filesystem stores inside verbs.
    """

    def __init__(
        self,
        session: "WebSession",
        kinds_store: ProjectKindsStore,
        completeness: CompletenessService,
    ) -> None:
        from curioshelf.web.session import WebSession as _WebSession

        if not isinstance(session, _WebSession):
            raise TypeError("StudioDesk requires a WebSession")
        self.session = session
        self.kinds_store = kinds_store
        self.completeness = completeness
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
            # Product verbs (GA M1): kinds are project config; entities/docs share chrome.
            "declare_kinds": self.declare_kinds,
            "create_entity": self.create_entity,
            "query_completeness": self.query_completeness,
            "open_facet": self.open_facet,
        }

    def structure_catalog(self) -> list[dict[str, Any]]:
        """Base story/VCS kinds plus project game kinds (peer Interactive section)."""
        catalog = [dict(section=g["section"], items=list(g["items"])) for g in BASE_STRUCTURE]
        project_items = self.state.project_kinds.structure_items()
        if project_items:
            catalog.append({"section": "Interactive", "items": project_items})
        return catalog

    def observe(self) -> dict[str, Any]:
        """Structured chrome snapshot for acceptance asserts (no DOM)."""
        st = self.state
        catalog = self.structure_catalog()
        if st.active_facet and str(st.structure_id).startswith("facet:"):
            item = {
                "id": st.structure_id,
                "label": f"Facet: {st.active_facet}",
                "kind": None,
            }
        else:
            item = structure_item(st.structure_id, catalog)
        cms = graph.cms_info(self.session)
        docs = self._filtered_documents()
        project_path = st.project_root or self.session.app.current_project_path
        title = "CurioShelf"
        if cms.get("open"):
            title = cms.get("run_id") or cms.get("universe") or title
        elif project_path:
            title = Path(project_path).name
        return {
            "tool": st.tool,
            "tools": list(TOOLS),
            "structure_id": st.structure_id,
            "structure_label": item["label"],
            "structure_kind": item["kind"],
            "structure_catalog": catalog,
            "structure_sections": [g["section"] for g in catalog],
            "project_kind_ids": st.project_kinds.kind_ids(),
            "status_ladder": list(st.project_kinds.status_ladder),
            "completeness_facets": self._completeness_facets(),
            "active_facet": st.active_facet,
            "empty_next_action": st.empty_next_action,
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
            "workspace_title": title,
            "principal": cms.get("principal"),
            "document": self._document_summary(st.document),
            "inspector_sticky": bool(st.document_open and st.selected_id),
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
        if tool == "interactive":
            # Interactive lens: browse project kinds (peer to Structure checkout kinds).
            items = self.state.project_kinds.structure_items()
            if items:
                return self.select_structure(structure_id=items[0]["id"])
            self.state.list_open = True
            self.state.documents = []
            return {"ok": True, "tool": tool, "list_count": 0}
        return {"ok": True, "tool": tool}

    def select_structure(self, *, structure_id: str) -> dict[str, Any]:
        catalog = self.structure_catalog()
        item = structure_item(structure_id, catalog)
        if item["id"] != structure_id and structure_id not in {
            i["id"] for g in catalog for i in g["items"]
        }:
            return {"ok": False, "error": f"unknown structure {structure_id!r}"}
        # Prefer exact id when present
        for group in catalog:
            for candidate in group["items"]:
                if candidate["id"] == structure_id:
                    item = candidate
                    break
        self.state.structure_id = item["id"]
        self.state.selected_id = None
        self.state.trail = []
        self.state.document = None
        self.state.document_open = False
        self.state.list_open = True
        self.state.active_facet = None
        self.state.empty_next_action = None
        kind = item.get("kind")
        if item.get("origin") == "project_kind" or (
            kind and kind in self.state.project_kinds.templates
        ):
            return self._load_kind_documents(kind=str(kind))
        return self._load_documents(kind=kind)

    def filter_list(self, *, query: str = "") -> dict[str, Any]:
        self.state.list_filter = query or ""
        return {"ok": True, "list_count": len(self._filtered_documents())}

    def open_document(self, *, entity_id: str, reset: bool = True) -> dict[str, Any]:
        # Project-kind entities share the same document chrome as CMS/checkout nodes.
        kind_summary = self.state.project_kinds.entity_summary(entity_id)
        if kind_summary is not None:
            data = kind_summary
        else:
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
        ok = bool(out.get("ok"))
        if ok and path:
            self.state.project_root = Path(path)
            self.state.project_kinds = ProjectKinds()
        return {"ok": ok, **out}

    def open_project(self, *, path: str) -> dict[str, Any]:
        out = self.session.load_project(path)
        ok = bool(out.get("ok"))
        if ok:
            root = Path(path)
            self.state.project_root = root
            self.state.project_kinds = self.kinds_store.load(root)
        return {"ok": ok, **out, "project_kind_ids": self.state.project_kinds.kind_ids()}

    def declare_kinds(
        self,
        *,
        kinds_path: str | Path | None = None,
        kinds: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Product: Mina declares project kinds + status ladder into project config."""
        root = self.state.project_root or self.session.app.current_project_path
        if root is None:
            return {"ok": False, "error": "no project loaded"}
        root = Path(root)
        self.state.project_root = root
        if kinds_path is not None:
            payload = load_kinds_file(Path(kinds_path))
        elif kinds is not None:
            payload = dict(kinds)
        else:
            return {"ok": False, "error": "kinds_path or kinds required"}
        ladder = tuple(payload.get("status_ladder") or self.state.project_kinds.status_ladder)
        self.state.project_kinds.status_ladder = ladder
        templates = payload.get("templates") or payload.get("kinds") or {}
        if not templates:
            return {"ok": False, "error": "no templates in kinds payload"}
        self.state.project_kinds.register_templates(templates)
        self.kinds_store.save(root, self.state.project_kinds)
        return {
            "ok": True,
            "project_kind_ids": self.state.project_kinds.kind_ids(),
            "status_ladder": list(self.state.project_kinds.status_ladder),
            "structure_sections": [g["section"] for g in self.structure_catalog()],
        }

    def create_entity(
        self,
        *,
        kind: str,
        entity_id: str,
        name: str | None = None,
        status: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Product: create an entity of a declared project kind (required states empty)."""
        root = self.state.project_root or self.session.app.current_project_path
        if kind not in self.state.project_kinds.templates:
            return {
                "ok": False,
                "error": f"unknown kind {kind!r}; declare it in project kinds first",
            }
        try:
            ent = self.state.project_kinds.create_entity(
                kind=kind,
                entity_id=entity_id,
                name=name,
                status=status,
                metadata=metadata,
            )
        except (KeyError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        if root is not None:
            self.kinds_store.save(Path(root), self.state.project_kinds)
        summary = self.state.project_kinds.entity_summary(ent.id)
        if self.state.tool == "interactive" or self.state.structure_id == kind:
            self._load_kind_documents(kind=kind)
        return {"ok": True, "entity": summary}

    def query_completeness(
        self,
        *,
        kind: str | None = None,
        below: str | None = None,
        missing_state: str | None = None,
    ) -> dict[str, Any]:
        """Product: list entities below a status and/or missing a required state (GA-02)."""
        return self.completeness.query(
            self.state.project_kinds,
            kind=kind,
            below=below,
            missing_state=missing_state,
        )

    def open_facet(self, *, facet: str) -> dict[str, Any]:
        """Product: open a completeness smart-collection (GA-UX-02)."""
        known = {
            "below_final",
            "missing_required_state",
            "stale",
            "pinned_stale",
            "needs_review",
        }
        if facet not in known:
            return {"ok": False, "error": f"unknown facet {facet!r}"}
        facets = self.completeness.facets(self.state.project_kinds)
        count = int(facets.get(facet) or 0)
        self.state.active_facet = facet
        self.state.tool = "interactive"
        self.state.list_open = True
        self.state.document_open = False
        self.state.selected_id = None
        self.state.document = None
        self.state.empty_next_action = self.completeness.next_action(
            facet, empty=(count == 0)
        )

        docs: list[dict[str, Any]] = []
        for ent in self.state.project_kinds.entities.values():
            summary = self.state.project_kinds.entity_summary(ent.id) or {}
            missing = list(summary.get("missing_states") or [])
            ladder = list(self.state.project_kinds.status_ladder)
            final = ladder[-1] if ladder else "final"
            status_idx = ladder.index(ent.status) if ent.status in ladder else -1
            final_idx = ladder.index(final) if final in ladder else None
            pinned = bool((ent.metadata or {}).get("pinned"))
            stale = bool((ent.metadata or {}).get("stale"))
            needs_review = bool((ent.metadata or {}).get("needs_review"))
            match = False
            if facet == "missing_required_state" and missing:
                match = True
            elif facet == "below_final" and final_idx is not None and status_idx < final_idx:
                match = True
            elif facet == "stale" and stale and not pinned:
                match = True
            elif facet == "pinned_stale" and stale and pinned:
                match = True
            elif facet == "needs_review" and needs_review:
                match = True
            if not match:
                continue
            docs.append(
                {
                    "id": ent.id,
                    "local_id": ent.id,
                    "name": ent.name,
                    "kind": ent.kind,
                    "origin": "project_kind",
                    "complete": summary.get("complete"),
                    "missing_states": missing,
                    "status": ent.status,
                }
            )
        self.state.documents = docs
        self.state.structure_id = f"facet:{facet}"
        return {
            "ok": True,
            "facet": facet,
            "list_count": len(docs),
            "empty_next_action": self.state.empty_next_action,
            "facets": facets,
        }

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
        if self.state.list_open:
            item = structure_item(self.state.structure_id, self.structure_catalog())
            kind = item.get("kind")
            if item.get("origin") == "project_kind" or (
                kind and kind in self.state.project_kinds.templates
            ):
                self._load_kind_documents(kind=str(kind))
            elif self.session.app.is_cms_open():
                self._load_documents(kind=kind)
        if self.state.selected_id:
            self.open_document(entity_id=self.state.selected_id, reset=False)
        return {"ok": True, "status": self.session.status()}

    # --- internals ------------------------------------------------------------

    def _completeness_facets(self) -> dict[str, Any]:
        return self.completeness.facets(self.state.project_kinds)

    @staticmethod
    def _tool_names() -> list[str]:
        try:
            from curioshelf.tools import TOOLS

            return sorted(TOOLS)
        except Exception:  # noqa: BLE001
            return []

    def _load_kind_documents(self, *, kind: str) -> dict[str, Any]:
        docs = []
        for ent in self.state.project_kinds.entities.values():
            if ent.kind != kind:
                continue
            summary = self.state.project_kinds.entity_summary(ent.id) or {}
            docs.append(
                {
                    "id": ent.id,
                    "local_id": ent.id,
                    "name": ent.name,
                    "kind": ent.kind,
                    "origin": "project_kind",
                    "complete": summary.get("complete"),
                    "missing_states": summary.get("missing_states"),
                    "status": ent.status,
                }
            )
        self.state.documents = docs
        return {"ok": True, "list_count": len(self._filtered_documents()), "counts": {"kind": kind}}

    def _load_documents(self, *, kind: str | None) -> dict[str, Any]:
        if not self.session.app.is_cms_open():
            # Catalog browse still works without a universe (GA-01: story kinds remain).
            self.state.documents = []
            return {"ok": True, "list_count": 0, "counts": {"cms": False}}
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
        states = doc.get("states")
        state_count = doc.get("state_count")
        if state_count is None:
            state_count = len(states or [])
        return {
            "id": doc.get("id") or doc.get("local_id"),
            "name": doc.get("name"),
            "kind": doc.get("kind"),
            "origin": doc.get("origin"),
            "status": doc.get("status"),
            "complete": doc.get("complete"),
            "missing_states": list(doc.get("missing_states") or []),
            "required_states": list(doc.get("required_states") or []),
            "metadata": dict(doc.get("metadata") or {}),
            "edge_totals": totals,
            "attribute_labels": [a.get("label") for a in (doc.get("attributes") or [])],
            "state_count": state_count,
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
