"""Studio desk — product action layer (UI actions without a browser).

Mirrors the Sanity-like CurioShelf Studio chrome (``web/static/js/app.js``). The
browser posts the same verbs over HTTP; host clients and ``StudioHarness`` call
them in-process. Acceptance stories assert on ``observe()``, never DOM selectors.

Built only via ``curioshelf.di.inject_studio_desk`` so leaf services
(jobs/tokens/plugins/gen/…) are injected — adapters must not ``StudioDesk(...)``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from curioshelf.assets.acquire import AcquireService, parse_binding
from curioshelf.assets.binding import ArtifactCommitService
from curioshelf.assets.cas import ContentAddressedStore, FilesystemCas
from curioshelf.assets.manifest import ManifestRoundTripService
from curioshelf.assets.measure import ImageMeasureService
from curioshelf.assets.mesh import MeshMeasureService
from curioshelf.assets.svg import SvgMeasureService
from curioshelf.audio import AudioService
from curioshelf.avatars import AvatarService
from curioshelf.gen import (
    CandidateService,
    ContractService,
    GenService,
    ProduceGraphService,
)
from curioshelf.host.jobs import JobService
from curioshelf.host.plugins import HostPluginRegistry
from curioshelf.host.tokens import TokenService
from curioshelf.kinds.completeness import CompletenessService
from curioshelf.kinds.store import ProjectKindsStore
from curioshelf.l10n import L10nService
from curioshelf.packs import PackService
from curioshelf.project_kinds import ProjectKinds, load_kinds_file
from curioshelf.scene3d import Scene3DService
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
    active_tab: str | None = None
    preview: dict[str, Any] | None = None
    plugin_namespaces: list[str] = field(default_factory=list)
    auth_principal: str | None = None
    auth_scopes: list[str] = field(default_factory=list)
    last_job_id: str | None = None
    last_question_id: str | None = None
    contact_sheet: dict[str, Any] | None = None
    localization_table: dict[str, Any] | None = None
    listening: dict[str, Any] | None = None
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
        session: Any,
        kinds_store: ProjectKindsStore,
        completeness: CompletenessService,
        measure: ImageMeasureService,
        cas: ContentAddressedStore,
        manifest: ManifestRoundTripService,
        plugins: HostPluginRegistry,
        jobs: JobService,
        tokens: TokenService,
        gen: GenService,
        candidates: CandidateService,
        contracts: ContractService,
        produce: ProduceGraphService,
        commit: ArtifactCommitService,
        acquire: AcquireService,
        mesh: MeshMeasureService,
        svg: SvgMeasureService,
        packs: PackService,
        avatars: AvatarService,
        l10n: L10nService,
        audio: AudioService,
        scene3d: Scene3DService,
    ) -> None:
        from curioshelf.web.session import WebSession as _WebSession

        if not isinstance(session, _WebSession):
            raise TypeError("StudioDesk requires a WebSession")
        self.session = session
        self.kinds_store = kinds_store
        self.completeness = completeness
        self.measure = measure
        self.cas = cas
        self.manifest = manifest
        self.plugins = plugins
        self.jobs = jobs
        self.tokens = tokens
        self.gen = gen
        self.candidates = candidates
        self.contracts = contracts
        self.produce = produce
        self.commit = commit
        self.acquire = acquire
        self.mesh = mesh
        self.svg = svg
        self.packs = packs
        self.avatars = avatars
        self.l10n = l10n
        self.audio = audio
        self.scene3d = scene3d
        self.state = StudioState()

    # --- dispatch -------------------------------------------------------------

    def do(self, verb: str, **params: Any) -> dict[str, Any]:
        """Run one studio verb; returns a result dict with ``ok`` and observation bits."""
        fn = self._verbs().get(verb)
        if fn is None:
            return {"ok": False, "error": f"unknown verb {verb!r}", "verb": verb}
        try:
            out = fn(**params)
        except Exception as exc:
            self.state.last_error = str(exc)
            self.state.log.append(f"{verb} → error")
            return {
                "ok": False,
                "error": str(exc),
                "verb": verb,
                "observe": self.observe(),
            }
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
            "merge_into_object": self.merge_into_object,
            "split_variant": self.split_variant,
            "rename_variant": self.rename_variant,
            "move_variant": self.move_variant,
            "link_entities": self.link_entities,
            "unlink_entities": self.unlink_entities,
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
            # Product verbs (GA M2): measure / manifest round-trip / preview.
            "measure_artifact": self.measure_artifact,
            "import_manifest": self.import_manifest,
            "export_layout": self.export_layout,
            "export_check": self.export_check,
            "open_preview": self.open_preview,
            # Product verbs (GA M3): host plugins / jobs / tokens / runs.
            "register_plugins": self.register_plugins,
            "discover_plugins": self.discover_plugins,
            "submit_job": self.submit_job,
            "get_job": self.get_job,
            "list_jobs": self.list_jobs,
            "cancel_job": self.cancel_job,
            "retry_job": self.retry_job,
            "pull_jobs": self.pull_jobs,
            "issue_token": self.issue_token,
            "authenticate": self.authenticate,
            "open_job_run": self.open_job_run,
            # Product verbs (GA M4): gen / candidates / contracts / stale.
            "load_gen_templates": self.load_gen_templates,
            "gen_comfy_health": self.gen_comfy_health,
            "gen_comfy_submit": self.gen_comfy_submit,
            "gen_judge": self.gen_judge,
            "gen_complete": self.gen_complete,
            "resolve_secret": self.resolve_secret,
            "open_question": self.open_question,
            "judge_candidates": self.judge_candidates,
            "select_candidate": self.select_candidate,
            "reject_candidate": self.reject_candidate,
            "open_contact_sheet": self.open_contact_sheet,
            "load_contracts": self.load_contracts,
            "verify_contracts": self.verify_contracts,
            "promote_entity": self.promote_entity,
            "record_produce": self.record_produce,
            "mark_upstream_changed": self.mark_upstream_changed,
            "list_stale": self.list_stale,
            "regenerate_stale": self.regenerate_stale,
            "pin_entity": self.pin_entity,
            # Product verbs (GA M5): mesh/svg measure, packs, avatars, fan-out.
            "measure_mesh": self.measure_mesh,
            "measure_svg": self.measure_svg,
            "load_packs": self.load_packs,
            "list_packs": self.list_packs,
            "resolve_pack_overlay": self.resolve_pack_overlay,
            "release_manifest": self.release_manifest,
            "promote_release": self.promote_release,
            "import_roster": self.import_roster,
            "freeze_recipe": self.freeze_recipe,
            "audit_recipe": self.audit_recipe,
            "export_roster": self.export_roster,
            "fan_out_lock": self.fan_out_lock,
            "mark_lock_changed": self.mark_lock_changed,
            # Product verbs (GA M6): localization + audio.
            "import_strings": self.import_strings,
            "translate_batch": self.translate_batch,
            "mark_l10n_source_changed": self.mark_l10n_source_changed,
            "open_localization_table": self.open_localization_table,
            "approve_translation": self.approve_translation,
            "export_l10n_overlays": self.export_l10n_overlays,
            "export_l10n_check": self.export_l10n_check,
            "measure_audio": self.measure_audio,
            "open_listening_review": self.open_listening_review,
            "listening_accept": self.listening_accept,
            "audio_prescreen": self.audio_prescreen,
            "verify_audio": self.verify_audio,
            "mark_harmony_changed": self.mark_harmony_changed,
            "import_audio_kit": self.import_audio_kit,
            "export_audio_kit": self.export_audio_kit,
            # Product verbs (M7): acquire bytes + bind to cells (PBD host path).
            "commit_artifact": self.commit_artifact,
            "ingest_bytes": self.ingest_bytes,
            "produce_cell": self.produce_cell,
            "img2img": self.img2img,
            "join_artifacts": self.join_artifacts,
            "attach_digest": self.attach_digest,
            # Product verbs (M8): scene3d materials / meshes / compounds / preview.
            "ensure_scene3d_kinds": self.ensure_scene3d_kinds,
            "create_material": self.create_material,
            "create_mesh": self.create_mesh,
            "create_textured_mesh": self.create_textured_mesh,
            "create_compound": self.create_compound,
            "render_preview": self.render_preview,
        }

    def structure_catalog(self) -> list[dict[str, Any]]:
        """Base story/VCS kinds plus project game kinds (peer Interactive section)."""
        catalog = [
            dict(section=g["section"], items=list(g["items"])) for g in BASE_STRUCTURE
        ]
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
            "runs": list((st.runs or {}).get("runs") or []),
            "active_tab": st.active_tab,
            "preview": st.preview,
            "plugin_namespaces": list(st.plugin_namespaces),
            "auth_principal": st.auth_principal,
            "auth_scopes": list(st.auth_scopes),
            "last_job_id": st.last_job_id,
            "last_question_id": st.last_question_id,
            "contact_sheet": st.contact_sheet,
            "localization_table": st.localization_table,
            "listening": st.listening,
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
        # closing a universe closes the view, not the project: keep the catalogue and root that imports work on
        self.state = StudioState(
            rev=self.state.rev,
            log=self.state.log,
            project_kinds=self.state.project_kinds,
            project_root=self.state.project_root,
        )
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
                return {
                    "ok": False,
                    "error": data.get("error") or "could not load entity",
                }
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
        # Merge host jobs into Runs chrome (GA-UX-04).
        project = self.state.project_root or self.session.app.current_project_path
        job_rows = self.jobs.list(project_root=Path(project) if project else None)
        runs = list(data.get("runs") or [])
        for job in job_rows:
            runs.append(
                {
                    "id": job["id"],
                    "kind": "job",
                    "tool": job.get("tool"),
                    "status": job.get("status"),
                    "created_at": job.get("created_at"),
                    "updated_at": job.get("updated_at"),
                    "artifact_ids": job.get("artifact_ids") or [],
                    "entity_ids": [
                        e
                        for e in [
                            (job.get("params") or {}).get("entity_id"),
                            *list(job.get("artifact_ids") or []),
                        ]
                        if e
                    ],
                }
            )
        counts = dict(data.get("counts") or {})
        counts["job"] = len(job_rows)
        counts["total"] = len(runs)
        merged = {**data, "ok": True, "runs": runs, "counts": counts}
        self.state.runs = merged
        return {"ok": True, "runs": merged}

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

    def ops_execute(
        self, *, name: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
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
        return {
            "ok": ok,
            **out,
            "project_kind_ids": self.state.project_kinds.kind_ids(),
        }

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
        ladder = tuple(
            payload.get("status_ladder") or self.state.project_kinds.status_ladder
        )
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

    # -- repair: objects, variants and links (see curioshelf.kinds.repair) -------------------------------------------
    def _repair(self, verb: str, params: dict[str, Any]) -> dict[str, Any]:
        """Run one repair on the open project.  ``dry_run`` previews; otherwise it is saved and becomes a change set."""
        import hashlib
        import json
        from datetime import datetime, timezone

        from curioshelf.importfmt import changesets as cs
        from curioshelf.kinds.repair import WRITE_LOCK, RepairError, apply_operation

        p = dict(params)
        dry = bool(p.pop("dry_run", False))
        meta = {
            "origin": p.pop("origin", None) or "studio",
            "kind": p.pop("kind", None) or "web-ui",
            "run_id": p.pop("run_id", None),
            "note": p.pop("note", None),
            "principal": p.pop("principal", None),
            "client": p.pop("client", None),
        }
        if not cs.valid_label(str(meta["origin"])) or meta["kind"] not in cs.KINDS:
            return {"ok": False, "error": f"origin must be a short label and kind one of {list(cs.KINDS)}"}
        if meta["run_id"] is not None and not cs.valid_label(str(meta["run_id"])):
            return {"ok": False, "error": "run_id must be a short label"}
        root = self.state.project_root or self.session.app.current_project_path
        if root is None:
            return {"ok": False, "error": "no project loaded"}
        root = Path(root)
        with WRITE_LOCK:
            csid = None if dry else cs.new_id()
            try:
                work, out = apply_operation(self.state.project_kinds, verb, p, csid)
            except RepairError as exc:
                return {"ok": False, "error": str(exc)}
            if not dry:
                self.state.project_kinds = work
                self.kinds_store.save(root, work)
                op = json.dumps({"verb": verb, "params": p}, sort_keys=True, default=str)
                cs.ChangeSetLog(root).append(
                    {
                        "id": csid,
                        "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        **meta,
                        "operation": {"verb": verb, "params": p},
                        "stream_sha256": hashlib.sha256(op.encode()).hexdigest(),
                        "counts": out.counts,
                        "errors": 0,
                        "changes": out.changes[: cs.MAX_CHANGES],
                        "changes_truncated": len(out.changes) > cs.MAX_CHANGES,
                    }
                )
        return {"ok": True, "dry_run": dry, "changeset": csid, "counts": out.counts, "changes": out.changes}

    def merge_into_object(self, **params: Any) -> dict[str, Any]:
        """Repair: fold entities into one object, each becoming a variant (object_id, members=[{entity, variant}])."""
        return self._repair("merge_into_object", params)

    def split_variant(self, **params: Any) -> dict[str, Any]:
        """Repair: pull a variant out of an object into its own entity (object_id, variant, [new_id])."""
        return self._repair("split_variant", params)

    def rename_variant(self, **params: Any) -> dict[str, Any]:
        """Repair: rename a variant of an object (object_id, variant, to)."""
        return self._repair("rename_variant", params)

    def move_variant(self, **params: Any) -> dict[str, Any]:
        """Repair: move a variant to another object of the same kind (object_id, variant, to_object, [as_variant])."""
        return self._repair("move_variant", params)

    def link_entities(self, **params: Any) -> dict[str, Any]:
        """Repair: point an entity at another by name (source, relation, target)."""
        return self._repair("link_entities", params)

    def unlink_entities(self, **params: Any) -> dict[str, Any]:
        """Repair: remove a named link (source, relation)."""
        return self._repair("unlink_entities", params)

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
            if (
                (facet == "missing_required_state" and missing)
                or (
                    facet == "below_final"
                    and final_idx is not None
                    and status_idx < final_idx
                )
                or (facet == "stale" and stale and not pinned)
                or (facet == "pinned_stale" and stale and pinned)
                or (facet == "needs_review" and needs_review)
            ):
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

    # --- M2: measure / import / export / preview ------------------------------

    def measure_artifact(
        self,
        *,
        path: str | Path,
        frames: int | None = None,
        entity_id: str | None = None,
        state: str = "still",
    ) -> dict[str, Any]:
        """Product: measure PNG / sprite-strip (GA-03)."""
        record = self.measure.measure(Path(path), frames=frames)
        if entity_id and entity_id in self.state.project_kinds.entities:
            ent = self.state.project_kinds.entities[entity_id]
            slot = dict(ent.states.get(state) or {})
            slot["measurement"] = record
            ent.states[state] = slot
            root = self.state.project_root or self.session.app.current_project_path
            if root is not None:
                self.kinds_store.save(Path(root), self.state.project_kinds)
        return {
            "ok": True,
            "measurement": record,
            "entity_id": entity_id,
            "state": state,
        }

    def import_manifest(
        self,
        *,
        game_root: str | Path,
        format: str = "pbd",
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Product: import PBD or Boulder Roll manifests with provenance (GA-04…06)."""
        root = self.state.project_root or self.session.app.current_project_path
        if root is None:
            return {"ok": False, "error": "no project loaded"}
        root = Path(root)
        self.state.project_root = root
        fmt = (format or "pbd").lower()
        if fmt in {"pbd", "palebluedot", "pale-blue-dot"}:
            out = self.manifest.import_pbd(
                game_root=Path(game_root),
                project_root=root,
                kinds=self.state.project_kinds,
                provenance=provenance,
            )
        elif fmt in {"br", "boulderroll", "boulder-roll"}:
            out = self.manifest.import_br(
                game_root=Path(game_root),
                project_root=root,
                kinds=self.state.project_kinds,
                provenance=provenance,
            )
        else:
            return {"ok": False, "error": f"unknown manifest format {format!r}"}
        self.kinds_store.save(root, self.state.project_kinds)
        return out

    def export_layout(
        self,
        *,
        dest_root: str | Path,
        format: str = "pbd",
    ) -> dict[str, Any]:
        """Product: deterministic PBD layout export (GA-07)."""
        root = self.state.project_root or self.session.app.current_project_path
        if root is None:
            return {"ok": False, "error": "no project loaded"}
        root = Path(root)
        fmt = (format or "pbd").lower()
        if fmt not in {"pbd", "palebluedot", "pale-blue-dot"}:
            return {"ok": False, "error": f"export format {format!r} not supported yet"}
        cas = self.cas.bind(root) if isinstance(self.cas, FilesystemCas) else self.cas
        out = self.manifest.export_pbd(
            project_root=root,
            kinds=self.state.project_kinds,
            dest_root=Path(dest_root),
            cas=cas,
        )
        return out

    def export_check(
        self,
        *,
        game_root: str | Path,
        format: str = "pbd",
    ) -> dict[str, Any]:
        """Product: read-only export drift check (GA-08)."""
        root = self.state.project_root or self.session.app.current_project_path
        if root is None:
            return {"ok": False, "error": "no project loaded"}
        root = Path(root)
        cas = self.cas.bind(root) if isinstance(self.cas, FilesystemCas) else self.cas
        out = self.manifest.export_check(
            project_root=root,
            kinds=self.state.project_kinds,
            game_root=Path(game_root),
            cas=cas,
        )
        # Surface as a dry-run Run in chrome.
        self.state.tool = "runs"
        self.reload_runs()
        return out

    def open_preview(self, *, entity_id: str) -> dict[str, Any]:
        """Product: Preview tab at game size with measurement (GA-UX-03)."""
        opened = self.open_document(entity_id=entity_id)
        if not opened.get("ok"):
            return opened
        summary = self.state.project_kinds.entity_summary(entity_id) or {}
        states = summary.get("states") or {}
        still = states.get("still") or {}
        strip = states.get("strip") or {}
        measurement = still.get("measurement") or strip.get("measurement")
        missing_measurement = measurement is None
        tabs = ["attributes", "media", "runs", "preview"]
        tmpl = self.state.project_kinds.templates.get(summary.get("kind") or "")
        if tmpl and any(s.name == "vector" for s in tmpl.required_states):
            tabs.insert(2, "draft_canonical")
        preview = {
            "entity_id": entity_id,
            "tabs": tabs,
            "active_tab": "preview",
            "measurement": measurement,
            "missing_measurement": missing_measurement,
            "game_size": (measurement or {}).get("pixel_size")
            or (summary.get("metadata") or {}).get("size"),
            "frame_count": (measurement or {}).get("frame_count")
            or (strip.get("frames") if strip else None),
            "contact_strip": bool(strip.get("sha256") or strip.get("path")),
            "status": summary.get("status"),
            "review_stage": (summary.get("metadata") or {}).get("review_stage"),
            "status_orthogonal_to_review": True,
            "json_dump": False,
        }
        self.state.active_tab = "preview"
        self.state.preview = preview
        if self.state.document is not None:
            self.state.document = {
                **self.state.document,
                "preview": preview,
                "tabs": tabs,
            }
        return {
            "ok": True,
            "preview": preview,
            "document": self._document_summary(self.state.document),
        }

    # --- M3: plugins / jobs / tokens -----------------------------------------

    def register_plugins(
        self,
        *,
        plugins_path: str | Path | None = None,
        plugins: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Product: register host tools from project entry points / config (GA-09/10)."""
        import json

        root = self.state.project_root or self.session.app.current_project_path
        if root is None:
            return {"ok": False, "error": "no project loaded"}
        root = Path(root)
        if plugins_path is not None or plugins is not None:
            cfg_path = root / "curioshelf.json"
            data: dict[str, Any] = {}
            if cfg_path.is_file():
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if plugins_path is not None:
                payload = json.loads(Path(plugins_path).read_text(encoding="utf-8"))
            else:
                payload = dict(plugins or {})
            data["plugins"] = payload
            cfg_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        out = self.plugins.register_project_tools(root)
        self.state.plugin_namespaces = list(out.get("namespaces") or [])
        return out

    def discover_plugins(self) -> dict[str, Any]:
        root = self.state.project_root or self.session.app.current_project_path
        if root is None:
            return {"ok": False, "error": "no project loaded"}
        return self.plugins.discover(Path(root))

    def submit_job(
        self,
        *,
        tool: str,
        params: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        budget: int | None = None,
        worker: str | None = None,
    ) -> dict[str, Any]:
        """Product: async job submit (GA-12); mock runs in-process (GA-14)."""
        root = self.state.project_root or self.session.app.current_project_path
        out = self.jobs.submit(
            tool=tool,
            params=params,
            project_root=Path(root) if root else None,
            idempotency_key=idempotency_key,
            budget=budget,
            worker=worker,
        )
        # Redact tokens from observation strings
        if out.get("error"):
            out["error"] = self.tokens.redact(str(out["error"]))
        self.state.last_job_id = out.get("job_id") or out.get("id")
        return out

    def get_job(self, *, job_id: str) -> dict[str, Any]:
        row = self.jobs.get(job_id)
        if row is None:
            return {"ok": False, "error": f"unknown job {job_id}"}
        return {"ok": True, **row}

    def list_jobs(
        self,
        *,
        tool: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        root = self.state.project_root or self.session.app.current_project_path
        rows = self.jobs.list(
            project_root=Path(root) if root else None,
            tool=tool,
            status=status,
        )
        return {"ok": True, "jobs": rows, "count": len(rows)}

    def cancel_job(self, *, job_id: str | None = None) -> dict[str, Any]:
        job_id = job_id or self.state.last_job_id
        if not job_id:
            return {"ok": False, "error": "job_id required"}
        return self.jobs.cancel(job_id)

    def retry_job(self, *, job_id: str | None = None) -> dict[str, Any]:
        job_id = job_id or self.state.last_job_id
        if not job_id:
            return {"ok": False, "error": "job_id required"}
        out = self.jobs.retry(job_id)
        self.state.last_job_id = out.get("job_id") or out.get("id")
        return out

    def pull_jobs(self, *, backends: list[str], worker: str) -> dict[str, Any]:
        """Product: remote worker pull (GA-15)."""
        claimed = self.jobs.pull(backends=backends, worker=worker)
        if claimed is None:
            return {"ok": True, "claimed": None, "empty": True}
        return {"ok": True, "claimed": claimed, "empty": False}

    def issue_token(
        self,
        *,
        principal: str,
        scopes: list[str] | None = None,
        write_file: bool = True,
    ) -> dict[str, Any]:
        """Product: issue project-scoped ci/agent token (GA-13)."""
        root = self.state.project_root or self.session.app.current_project_path
        if root is None:
            return {"ok": False, "error": "no project loaded"}
        out = self.tokens.issue(
            project_root=Path(root), principal=principal, scopes=scopes
        )
        if out.get("ok") and write_file and out.get("token"):
            path = self.tokens.write_token_file(Path(root), str(out["token"]))
            out["token_file"] = str(path)
            # Do not leave raw token in observe log — strip from returned chrome later.
        return out

    def authenticate(
        self,
        *,
        token_file: str | Path | None = None,
        token_env: str | None = None,
    ) -> dict[str, Any]:
        """Product: authn from env/file only (GA-13)."""
        root = self.state.project_root or self.session.app.current_project_path
        if root is None:
            return {"ok": False, "error": "no project loaded"}
        out = self.tokens.authenticate(
            project_root=Path(root),
            token_file=token_file,
            token_env=token_env,
        )
        if out.get("ok"):
            self.state.auth_principal = out.get("principal")
            self.state.auth_scopes = list(out.get("scopes") or [])
        return out

    def open_job_run(self, *, job_id: str | None = None) -> dict[str, Any]:
        """Product: open a job as a Run detail (GA-UX-04)."""
        job_id = job_id or self.state.last_job_id
        if not job_id:
            return {"ok": False, "error": "job_id required"}
        row = self.jobs.get(job_id)
        if row is None:
            return {"ok": False, "error": f"unknown job {job_id}"}
        self.state.tool = "runs"
        self.state.selected_id = job_id
        self.state.document_open = True
        self.state.document = {
            "id": job_id,
            "name": row.get("tool"),
            "kind": "job",
            "status": row.get("status"),
            "tool": row.get("tool"),
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
            "artifact_ids": row.get("artifact_ids") or [],
            "log_tail": row.get("log_tail") or [],
            "raw_log_only": False,
        }
        self.reload_runs()
        return {"ok": True, "run": self.state.document, "job": row}

    # --- M4: gen / candidates / contracts / produce --------------------------

    def load_gen_templates(self, *, templates_path: str | Path) -> dict[str, Any]:
        """Product: versioned Comfy graph templates as CMS data (GA-16)."""
        out = self.gen.load_templates(Path(templates_path))
        # Keep tool-registry gen service in sync for run_tool paths.
        try:
            from curioshelf.tools.gen import get_tool_gen

            get_tool_gen().templates = dict(getattr(self.gen, "templates", {}) or {})
        except Exception:
            pass
        return out

    def gen_comfy_health(self, *, backend: str = "mock") -> dict[str, Any]:
        return self.gen.comfy_health(backend=backend)

    def gen_comfy_submit(
        self,
        *,
        template_id: str,
        seed: int = 0,
        backend: str = "mock",
        entity_id: str | None = None,
        state: str | None = None,
        profile: str | None = None,
        prompt: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"seed": seed}
        if entity_id:
            params["entity_id"] = entity_id
        if state:
            params["state"] = state
        if profile:
            params["profile"] = profile
        if prompt:
            params["prompt"] = prompt
        if model:
            params["ckpt_name"] = model
        if self.state.project_kinds is not None:
            self.gen.kinds = self.state.project_kinds
        return self.gen.comfy_submit(
            template_id=template_id, params=params, backend=backend
        )

    def gen_judge(
        self,
        *,
        candidates: list[dict[str, Any]] | None = None,
        criteria: list[str] | None = None,
        backend: str = "mock",
        budget: int | None = None,
    ) -> dict[str, Any]:
        return self.gen.judge(
            candidates=list(candidates or []),
            criteria=criteria,
            backend=backend,
            budget=budget,
        )

    def gen_complete(
        self,
        *,
        prompt: str,
        backend: str = "mock",
        role: str = "casual",
        budget: int | None = None,
        schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        out = self.gen.complete(
            prompt=prompt, backend=backend, role=role, budget=budget, schema=schema
        )
        if out.get("error"):
            out["error"] = self.gen.redact(str(out["error"]))
        return out

    def resolve_secret(
        self,
        *,
        name: str,
        env_file: str | Path | None = None,
    ) -> dict[str, Any]:
        """Product: secrets only from env-file / env (GA-18)."""
        return self.gen.resolve_secret(name=name, env_file=env_file)

    def open_question(
        self,
        *,
        entity_id: str,
        state: str = "still",
        n: int = 4,
        recipe: str | None = None,
        template_id: str | None = None,
        seeds: list[int] | None = None,
        criteria: list[str] | None = None,
    ) -> dict[str, Any]:
        """Product: per-cell generation question with N candidates (GA-19)."""
        out = self.candidates.open_question(
            self.state.project_kinds,
            entity_id=entity_id,
            state=state,
            n=n,
            recipe=recipe,
            template_id=template_id,
            seeds=seeds,
            criteria=criteria,
            gen=self.gen,
        )
        if out.get("ok"):
            self.state.last_question_id = out.get("question_id")
            self._persist_kinds()
        return out

    def judge_candidates(
        self,
        *,
        question_id: str | None = None,
        backend: str = "mock",
    ) -> dict[str, Any]:
        """Product: judge on template criteria including originality (GA-20)."""
        question_id = question_id or self.state.last_question_id
        if not question_id:
            return {"ok": False, "error": "question_id required"}
        return self.candidates.judge_question(
            self.state.project_kinds,
            question_id=question_id,
            gen=self.gen,
            backend=backend,
        )

    def select_candidate(
        self,
        *,
        question_id: str | None = None,
        candidate_id: str | None = None,
        policy: str = "auto",
        threshold: float = 0.75,
        actor: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Product: auto or human select (GA-21)."""
        question_id = question_id or self.state.last_question_id
        if not question_id:
            return {"ok": False, "error": "question_id required"}
        out = self.candidates.select_candidate(
            self.state.project_kinds,
            question_id=question_id,
            candidate_id=candidate_id,
            policy=policy,
            threshold=threshold,
            actor=actor,
            reason=reason,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def reject_candidate(
        self,
        *,
        question_id: str | None = None,
        candidate_id: str,
        actor: str,
        reason: str,
        requeue: bool = True,
    ) -> dict[str, Any]:
        """Product: reject one cell → re-queue only that cell (GA-22)."""
        question_id = question_id or self.state.last_question_id
        if not question_id:
            return {"ok": False, "error": "question_id required"}
        return self.candidates.reject_candidate(
            self.state.project_kinds,
            question_id=question_id,
            candidate_id=candidate_id,
            actor=actor,
            reason=reason,
            requeue=requeue,
        )

    def open_contact_sheet(
        self,
        *,
        question_id: str | None = None,
        principal: str | None = None,
        can_promote: bool | None = None,
    ) -> dict[str, Any]:
        """Product: candidate contact sheet + keyboard review (GA-UX-05)."""
        question_id = question_id or self.state.last_question_id
        if not question_id:
            return {"ok": False, "error": "question_id required"}
        principal = principal or self.state.auth_principal
        if can_promote is None:
            can_promote = (
                "project" in (self.state.auth_scopes or []) or principal is not None
            )
            if principal == "unauthorized":
                can_promote = False
        out = self.candidates.contact_sheet(
            self.state.project_kinds,
            question_id=question_id,
            principal=principal,
            can_promote=bool(can_promote),
        )
        if out.get("ok"):
            sheet = out.get("contact_sheet") or out.get("sheet")
            self.state.contact_sheet = sheet
            self.state.tool = "media"
            self.state.active_tab = "contact_sheet"
            self.state.document_open = True
            self.state.document = {
                "id": question_id,
                "name": (sheet or {}).get("entity_id"),
                "kind": "contact_sheet",
                "contact_sheet": sheet,
                "primary_ui": "contact_sheet",
            }
        return out

    def load_contracts(self, *, contracts_path: str | Path) -> dict[str, Any]:
        """Product: declare contracts as data (GA-23)."""
        return self.contracts.load(Path(contracts_path))

    def verify_contracts(
        self,
        *,
        entity_id: str | None = None,
        contract_id: str | None = None,
    ) -> dict[str, Any]:
        """Product: verify with stable rule ids (GA-23)."""
        out = self.contracts.verify(
            self.state.project_kinds,
            entity_id=entity_id,
            contract_id=contract_id,
        )
        if entity_id:
            self._persist_kinds()
        return out

    def promote_entity(
        self,
        *,
        entity_id: str,
        to_status: str,
        require_verify: bool = True,
    ) -> dict[str, Any]:
        """Product: promote gate requires verify evidence (GA-24)."""
        out = self.contracts.promote(
            self.state.project_kinds,
            entity_id=entity_id,
            to_status=to_status,
            require_verify=require_verify,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def record_produce(
        self,
        *,
        entity_id: str,
        state: str,
        recipe: str | None = None,
        seed: int | None = None,
        tool: str | None = None,
        version: str | None = None,
        inputs: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Product: produce records depends_on automatically (GA-25)."""
        out = self.produce.record_produce(
            self.state.project_kinds,
            entity_id=entity_id,
            state=state,
            recipe=recipe,
            seed=seed,
            tool=tool,
            version=version,
            inputs=inputs,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def mark_upstream_changed(
        self,
        *,
        entity_id: str,
        state: str | None = None,
    ) -> dict[str, Any]:
        out = self.produce.mark_upstream_changed(
            self.state.project_kinds, entity_id=entity_id, state=state
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def list_stale(self) -> dict[str, Any]:
        return self.produce.list_stale(self.state.project_kinds)

    def regenerate_stale(
        self,
        *,
        kind: str | None = None,
        budget: int | None = None,
        force: bool = False,
        keep_seed: bool = False,
    ) -> dict[str, Any]:
        """Product: regenerate --stale rebuilds affected chain (GA-26/27)."""
        out = self.produce.regenerate_stale(
            self.state.project_kinds,
            kind=kind,
            budget=budget,
            force=force,
            keep_seed=keep_seed,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def pin_entity(
        self,
        *,
        entity_id: str,
        state: str | None = None,
        pinned: bool = True,
    ) -> dict[str, Any]:
        """Product: pin hand-approved finals (GA-27)."""
        out = self.produce.pin(
            self.state.project_kinds,
            entity_id=entity_id,
            state=state,
            pinned=pinned,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    # --- M5: mesh/svg / packs / avatars --------------------------------------

    def measure_mesh(
        self,
        *,
        path: str | Path,
        entity_id: str | None = None,
        state: str = "mesh",
    ) -> dict[str, Any]:
        """Product: measure OBJ/GLB LODs, pivot, materials (GA-28)."""
        record = self.mesh.measure(Path(path))
        if entity_id and entity_id in self.state.project_kinds.entities:
            ent = self.state.project_kinds.entities[entity_id]
            slot = dict(ent.states.get(state) or {})
            slot["measurement"] = record
            slot["triangles"] = record.get("triangles")
            slot["lods"] = record.get("lods")
            ent.states[state] = slot
            ent.metadata["lods"] = record.get("lods")
            self._persist_kinds()
        return {
            "ok": True,
            "measurement": record,
            "turntable_preview": bool(record.get("turntable_preview")),
            "entity_id": entity_id,
        }

    def measure_svg(
        self,
        *,
        path: str | Path,
        game_size: list[int] | None = None,
        entity_id: str | None = None,
        state: str = "vector",
    ) -> dict[str, Any]:
        """Product: measure SVG palette slots + raster preview (GA-29)."""
        record = self.svg.measure(Path(path), game_size=game_size)
        if entity_id and entity_id in self.state.project_kinds.entities:
            ent = self.state.project_kinds.entities[entity_id]
            slot = dict(ent.states.get(state) or {})
            slot["measurement"] = record
            ent.states[state] = slot
            self._persist_kinds()
        return {"ok": True, "measurement": record, "entity_id": entity_id}

    def load_packs(self, *, packs_path: str | Path) -> dict[str, Any]:
        return self.packs.load(Path(packs_path))

    def list_packs(self) -> dict[str, Any]:
        return self.packs.list_packs()

    def resolve_pack_overlay(
        self,
        *,
        chapter: str | None = None,
        language: str | None = None,
        region: str | None = None,
    ) -> dict[str, Any]:
        return self.packs.resolve_overlay(
            chapter=chapter, language=language, region=region
        )

    def release_manifest(self, *, tag: str) -> dict[str, Any]:
        return self.packs.release_manifest(tag=tag)

    def promote_release(self, *, tag: str, channel: str = "stable") -> dict[str, Any]:
        """Product: explicit Workflows promote for packs (GA-30)."""
        out = self.packs.promote_release(tag=tag, channel=channel)
        if out.get("ok"):
            self.state.tool = "runs"
            self.state.document_open = True
            self.state.document = {
                "id": tag,
                "name": tag,
                "kind": "release",
                "badge": out.get("badge") or channel,
                "channel": channel,
                "composition_unit": True,
            }
        return out

    def import_roster(self, *, roster_path: str | Path) -> dict[str, Any]:
        out = self.avatars.import_roster(
            self.state.project_kinds, roster_path=Path(roster_path)
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def freeze_recipe(
        self,
        *,
        entity_id: str,
        seed: int | None = None,
        builder_version: str = "1",
    ) -> dict[str, Any]:
        out = self.avatars.freeze_recipe(
            self.state.project_kinds,
            entity_id=entity_id,
            seed=seed,
            builder_version=builder_version,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def audit_recipe(self, *, entity_id: str) -> dict[str, Any]:
        out = self.avatars.audit_recipe(self.state.project_kinds, entity_id=entity_id)
        if entity_id in self.state.project_kinds.entities:
            self._persist_kinds()
        return out

    def export_roster(self, *, dest_path: str | Path) -> dict[str, Any]:
        return self.avatars.export_roster(
            self.state.project_kinds, dest_path=Path(dest_path)
        )

    def fan_out_lock(
        self,
        *,
        entity_id: str,
        template_id: str = "character-lock",
        waves: list[str] | None = None,
    ) -> dict[str, Any]:
        out = self.avatars.fan_out_lock(
            self.state.project_kinds,
            entity_id=entity_id,
            template_id=template_id,
            waves=waves,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def mark_lock_changed(self, *, entity_id: str) -> dict[str, Any]:
        out = self.avatars.mark_lock_changed(
            self.state.project_kinds, entity_id=entity_id
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    # --- M6: localization + audio --------------------------------------------

    def import_strings(
        self,
        *,
        extract_path: str | Path,
        kind: str = "string-key",
    ) -> dict[str, Any]:
        """Product: import string entities from host extract (GA-34)."""
        out = self.l10n.import_strings(
            self.state.project_kinds, extract_path=Path(extract_path), kind=kind
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def translate_batch(
        self,
        *,
        language: str,
        keys: list[str] | None = None,
        glossary: dict[str, str] | None = None,
        backend: str = "mock",
        budget: int | None = None,
        wave: str = "wave1",
    ) -> dict[str, Any]:
        """Product: gen.translate batches with glossary + placeholders (GA-35)."""
        out = self.l10n.translate_batch(
            self.state.project_kinds,
            language=language,
            keys=keys,
            glossary=glossary,
            backend=backend,
            budget=budget,
            wave=wave,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def mark_l10n_source_changed(
        self,
        *,
        entity_id: str | None = None,
        glossary_key: str | None = None,
    ) -> dict[str, Any]:
        """Product: English/glossary change marks affected translations stale (GA-36)."""
        out = self.l10n.mark_source_changed(
            self.state.project_kinds,
            entity_id=entity_id,
            glossary_key=glossary_key,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def open_localization_table(
        self,
        *,
        language: str,
        stale_only: bool = False,
        wave: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Product: Interactive localization table browse (GA-UX-07 / GA-36)."""
        out = self.l10n.review_table(
            self.state.project_kinds,
            language=language,
            stale_only=stale_only,
            wave=wave,
            status=status,
        )
        if out.get("ok"):
            table = out.get("table")
            self.state.localization_table = table
            self.state.tool = "interactive"
            self.state.document_open = True
            self.state.document = {
                "id": f"l10n:{language}",
                "name": f"Localization {language}",
                "kind": "localization_table",
                "localization_table": table,
                "interactive_browse": True,
            }
        return out

    def approve_translation(
        self,
        *,
        entity_id: str,
        language: str,
        target: str | None = None,
        actor: str = "pbd.artlead",
    ) -> dict[str, Any]:
        out = self.l10n.approve_translation(
            self.state.project_kinds,
            entity_id=entity_id,
            language=language,
            target=target,
            actor=actor,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def export_l10n_overlays(
        self,
        *,
        dest_root: str | Path,
        languages: list[str],
    ) -> dict[str, Any]:
        """Product: deterministic l10n/<lang>.json export (GA-37)."""
        return self.l10n.export_overlays(
            self.state.project_kinds,
            dest_root=Path(dest_root),
            languages=languages,
        )

    def export_l10n_check(
        self,
        *,
        game_root: str | Path,
        languages: list[str],
    ) -> dict[str, Any]:
        """Product: export --check for overlay drift (GA-37)."""
        out = self.l10n.export_check(
            self.state.project_kinds,
            game_root=Path(game_root),
            languages=languages,
        )
        self.state.tool = "runs"
        return out

    def measure_audio(
        self,
        *,
        path: str | Path,
        entity_id: str | None = None,
        state: str = "stem",
    ) -> dict[str, Any]:
        """Product: measure audio duration/loudness/loop seam (GA-38)."""
        record = self.audio.measure(Path(path))
        if entity_id and entity_id in self.state.project_kinds.entities:
            ent = self.state.project_kinds.entities[entity_id]
            slot = dict(ent.states.get(state) or {})
            slot["measurement"] = record
            ent.states[state] = slot
            self._persist_kinds()
        return {
            "ok": True,
            "measurement": record,
            "waveform_preview": bool(record.get("waveform_preview")),
            "playback": bool(record.get("playback")),
            "entity_id": entity_id,
        }

    def open_listening_review(
        self,
        *,
        entity_id: str,
        state: str = "stem",
    ) -> dict[str, Any]:
        """Product: listening-review pane (GA-UX-06 / GA-40)."""
        out = self.audio.open_listening_review(
            self.state.project_kinds, entity_id=entity_id, state=state
        )
        if out.get("ok"):
            pane = out.get("listening") or out.get("pane")
            self.state.listening = pane
            self.state.tool = "media"
            self.state.active_tab = "listening"
            self.state.document_open = True
            self.state.document = {
                "id": entity_id,
                "name": entity_id,
                "kind": "listening_review",
                "listening": pane,
                "primary_ui": "listening_pane",
            }
            self._persist_kinds()
        return out

    def listening_accept(
        self,
        *,
        entity_id: str,
        state: str = "stem",
        actor: str = "pbd.artlead",
        accept: bool = True,
        reason: str | None = None,
    ) -> dict[str, Any]:
        out = self.audio.listening_accept(
            self.state.project_kinds,
            entity_id=entity_id,
            state=state,
            actor=actor,
            accept=accept,
            reason=reason,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def audio_prescreen(
        self,
        *,
        entity_id: str,
        state: str = "stem",
    ) -> dict[str, Any]:
        return self.audio.prescreen(
            self.state.project_kinds, entity_id=entity_id, state=state
        )

    def verify_audio(
        self,
        *,
        entity_id: str,
        contract: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Product: music/effect verify rules (GA-41)."""
        out = self.audio.verify_audio(
            self.state.project_kinds, entity_id=entity_id, contract=contract
        )
        self._persist_kinds()
        return out

    def mark_harmony_changed(self, *, entity_id: str) -> dict[str, Any]:
        out = self.audio.mark_harmony_changed(
            self.state.project_kinds, entity_id=entity_id
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def import_audio_kit(self, *, kit_path: str | Path) -> dict[str, Any]:
        out = self.audio.import_kit(self.state.project_kinds, kit_path=Path(kit_path))
        if out.get("ok"):
            self._persist_kinds()
        return out

    def export_audio_kit(self, *, dest_path: str | Path) -> dict[str, Any]:
        return self.audio.export_kit(
            self.state.project_kinds, dest_path=Path(dest_path)
        )

    # --- M7: acquire + bind (upload / produce / join → cell) -----------------

    def _project_root_or_error(self) -> Path | dict[str, Any]:
        root = self.state.project_root or self.session.app.current_project_path
        if root is None:
            return {"ok": False, "error": "no project loaded"}
        return Path(root)

    def commit_artifact(
        self,
        *,
        entity_id: str,
        state: str = "still",
        data_path: str | Path | None = None,
        data_hex: str | None = None,
        role: str = "tip",
        kind: str | None = None,
        run_id: str | None = None,
        recipe: str | None = None,
        tool: str | None = None,
        version: str | None = None,
        seed: int | None = None,
        provenance: dict[str, Any] | None = None,
        inputs: list[dict[str, Any]] | None = None,
        suffix: str = ".bin",
    ) -> dict[str, Any]:
        """Product: associate raw bytes with a cell (shared commit path)."""
        root = self._project_root_or_error()
        if isinstance(root, dict):
            return root
        if data_path is not None:
            raw = Path(data_path).read_bytes()
            suffix = Path(data_path).suffix or suffix
        elif data_hex is not None:
            raw = bytes.fromhex(data_hex)
        else:
            return {"ok": False, "error": "data_path or data_hex required"}
        binding = parse_binding(
            entity_id=entity_id,
            state=state,
            kind=kind,
            run_id=run_id,
            role=role,
            recipe=recipe,
            tool=tool,
            version=version,
            seed=seed,
        )
        out = self.commit.commit_artifact(
            self.state.project_kinds,
            self.cas,
            project_root=root,
            binding=binding,
            data=raw,
            provenance=provenance,
            inputs=inputs,
            suffix=suffix,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def ingest_bytes(
        self,
        *,
        entity_id: str,
        state: str = "still",
        path: str | Path | None = None,
        role: str = "tip",
        kind: str | None = None,
        run_id: str | None = None,
        recipe: str | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Product: third-party / handmade upload into a bound cell."""
        root = self._project_root_or_error()
        if isinstance(root, dict):
            return root
        binding = parse_binding(
            entity_id=entity_id,
            state=state,
            kind=kind,
            run_id=run_id,
            role=role,
            recipe=recipe,
            tool="ingest_bytes",
        )
        out = self.acquire.ingest_bytes(
            self.state.project_kinds,
            self.cas,
            project_root=root,
            binding=binding,
            path=path,
            provenance=provenance,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def produce_cell(
        self,
        *,
        entity_id: str,
        state: str = "still",
        template_id: str | None = None,
        n: int = 1,
        seeds: list[int] | None = None,
        backend: str = "mock",
        role: str = "tip",
        kind: str | None = None,
        run_id: str | None = None,
        recipe: str | None = None,
        params: dict[str, Any] | None = None,
        bind_each: bool = False,
    ) -> dict[str, Any]:
        """Product: text-to-image N takes; multi-take defaults to intermediates.

        For redraw-from-source use ``img2img``.
        """
        root = self._project_root_or_error()
        if isinstance(root, dict):
            return root
        binding = parse_binding(
            entity_id=entity_id,
            state=state,
            kind=kind,
            run_id=run_id,
            role=role,
            recipe=recipe,
            tool="gen.comfy.txt2img",
        )
        out = self.acquire.produce_cell(
            self.state.project_kinds,
            self.cas,
            project_root=root,
            binding=binding,
            template_id=template_id,
            n=n,
            seeds=seeds,
            backend=backend,
            params=params,
            bind_each=bind_each,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def img2img(
        self,
        *,
        entity_id: str,
        state: str = "still",
        source_digest: str | None = None,
        source_path: str | Path | None = None,
        source_entity_id: str | None = None,
        source_state: str | None = None,
        template_id: str | None = None,
        denoise: float | None = None,
        prompt: str | None = None,
        n: int = 1,
        seed: int | None = None,
        seeds: list[int] | None = None,
        backend: str = "mock",
        role: str = "tip",
        kind: str | None = None,
        run_id: str | None = None,
        recipe: str | None = None,
        params: dict[str, Any] | None = None,
        bind_each: bool = False,
    ) -> dict[str, Any]:
        """Product: image-to-image redraw from a source raster into a bound cell.

        Distinct from ``produce_cell`` (txt2img). Source via digest, path, or
        another cell's tip. Records ``depends_on`` the source digest.
        """
        root = self._project_root_or_error()
        if isinstance(root, dict):
            return root
        binding = parse_binding(
            entity_id=entity_id,
            state=state,
            kind=kind,
            run_id=run_id,
            role=role,
            recipe=recipe,
            tool="gen.comfy.img2img",
        )
        use_seeds = list(seeds) if seeds is not None else None
        use_n = n
        if seed is not None and use_seeds is None:
            use_seeds = [int(seed)]
            use_n = 1
        out = self.acquire.img2img(
            self.state.project_kinds,
            self.cas,
            project_root=root,
            binding=binding,
            source_digest=source_digest,
            source_path=source_path,
            source_entity_id=source_entity_id,
            source_state=source_state,
            template_id=template_id,
            denoise=denoise,
            prompt=prompt,
            n=use_n,
            seeds=use_seeds,
            backend=backend,
            params=params,
            bind_each=bind_each,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def join_artifacts(
        self,
        *,
        entity_id: str,
        state: str = "still",
        digests: list[str] | None = None,
        op: str = "hstrip",
        role: str = "tip",
        kind: str | None = None,
        run_id: str | None = None,
        recipe: str | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Product: compose N digests (strip join / concat) and bind result.

        Omit ``digests`` to join intermediate artifacts already on the cell
        (produce×N → join → tip).
        """
        root = self._project_root_or_error()
        if isinstance(root, dict):
            return root
        binding = parse_binding(
            entity_id=entity_id,
            state=state,
            kind=kind,
            run_id=run_id,
            role=role,
            recipe=recipe,
            tool=f"join.{op}",
        )
        out = self.acquire.join_artifacts(
            self.state.project_kinds,
            self.cas,
            project_root=root,
            binding=binding,
            digests=list(digests) if digests is not None else None,
            op=op,
            provenance=provenance,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def attach_digest(
        self,
        *,
        entity_id: str,
        state: str = "still",
        digest: str,
        role: str = "tip",
        kind: str | None = None,
        run_id: str | None = None,
        recipe: str | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Product: re-bind an existing CAS digest as a cell asset."""
        root = self._project_root_or_error()
        if isinstance(root, dict):
            return root
        binding = parse_binding(
            entity_id=entity_id,
            state=state,
            kind=kind,
            run_id=run_id,
            role=role,
            recipe=recipe,
            tool="attach_digest",
        )
        out = self.acquire.attach_digest(
            self.state.project_kinds,
            self.cas,
            project_root=root,
            binding=binding,
            digest=digest,
            provenance=provenance,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    # --- M8: scene3d (material / mesh / textured / compound + preview) -------

    def ensure_scene3d_kinds(self) -> dict[str, Any]:
        """Product: register material/mesh/textured_mesh/compound kinds."""
        out = self.scene3d.ensure_kinds(self.state.project_kinds)
        if out.get("ok"):
            self._persist_kinds()
        return out

    def create_material(
        self,
        *,
        entity_id: str,
        name: str | None = None,
        texture_entity_id: str | None = None,
        color: list[int] | None = None,
        tint: list[float] | None = None,
        repeat: float | None = None,
        fit: bool | None = None,
        glow: float | None = None,
        shine: float | None = None,
        spec: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Product: material = texture binding + shading params."""
        payload = dict(spec or {})
        if texture_entity_id is not None:
            payload["texture_entity_id"] = texture_entity_id
        if color is not None:
            payload["color"] = color
        if tint is not None:
            payload["tint"] = tint
        if repeat is not None:
            payload["repeat"] = repeat
        if fit is not None:
            payload["fit"] = fit
        if glow is not None:
            payload["glow"] = glow
        if shine is not None:
            payload["shine"] = shine
        out = self.scene3d.create_material(
            self.state.project_kinds,
            entity_id=entity_id,
            name=name,
            spec=payload,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def create_mesh(
        self,
        *,
        entity_id: str,
        name: str | None = None,
        primitive: str = "box",
        size: list[float] | None = None,
        slots: dict[str, str] | None = None,
        spec: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Product: mesh geometry + UV material slots."""
        payload = dict(spec or {})
        payload.setdefault("primitive", primitive)
        if size is not None:
            payload["size"] = size
        if slots is not None:
            payload["slots"] = slots
        out = self.scene3d.create_mesh(
            self.state.project_kinds,
            entity_id=entity_id,
            name=name,
            spec=payload,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def create_textured_mesh(
        self,
        *,
        entity_id: str,
        mesh_id: str,
        materials: dict[str, str] | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        """Product: mesh + material bindings on slots."""
        out = self.scene3d.create_textured_mesh(
            self.state.project_kinds,
            entity_id=entity_id,
            mesh_id=mesh_id,
            materials=materials,
            name=name,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def create_compound(
        self,
        *,
        entity_id: str,
        children: list[dict[str, Any]],
        name: str | None = None,
    ) -> dict[str, Any]:
        """Product: group textured meshes / compounds with transforms (pod assembly)."""
        out = self.scene3d.create_compound(
            self.state.project_kinds,
            entity_id=entity_id,
            children=children,
            name=name,
        )
        if out.get("ok"):
            self._persist_kinds()
        return out

    def render_preview(
        self,
        *,
        entity_id: str,
        size: int = 256,
        state: str = "preview",
        run_id: str | None = None,
    ) -> dict[str, Any]:
        """Product: render material/mesh/textured_mesh/compound preview → bound tip."""
        root = self._project_root_or_error()
        if isinstance(root, dict):
            return root
        out = self.scene3d.render_preview(
            self.state.project_kinds,
            self.cas,
            project_root=root,
            entity_id=entity_id,
            size=size,
            state=state,
            run_id=run_id,
        )
        if out.get("ok"):
            self._persist_kinds()
            # Surface in Studio preview pane
            self.state.preview = out.get("preview")
            self.state.active_tab = "preview"
        return out

    def _persist_kinds(self) -> None:
        root = self.state.project_root or self.session.app.current_project_path
        if root is not None:
            self.kinds_store.save(Path(root), self.state.project_kinds)

    # --- internals ------------------------------------------------------------

    def _completeness_facets(self) -> dict[str, Any]:
        return self.completeness.facets(self.state.project_kinds)

    @staticmethod
    def _tool_names() -> list[str]:
        try:
            from curioshelf.tools import TOOLS

            return sorted(TOOLS)
        except Exception:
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
        return {
            "ok": True,
            "list_count": len(self._filtered_documents()),
            "counts": {"kind": kind},
        }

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
        preview = doc.get("preview")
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
            "tabs": list(doc.get("tabs") or []),
            "preview": preview,
            "contact_sheet": doc.get("contact_sheet"),
            "localization_table": doc.get("localization_table"),
            "listening": doc.get("listening"),
            "primary_ui": doc.get("primary_ui"),
            "interactive_browse": doc.get("interactive_browse"),
            "badge": doc.get("badge"),
            "channel": doc.get("channel"),
            "composition_unit": doc.get("composition_unit"),
            "tool": doc.get("tool"),
            "created_at": doc.get("created_at"),
            "artifact_ids": list(doc.get("artifact_ids") or []),
            "raw_log_only": doc.get("raw_log_only"),
            "edge_totals": totals,
            "attribute_labels": [a.get("label") for a in (doc.get("attributes") or [])],
            "state_count": state_count,
            "outgoing_relations": [
                g.get("relation") for g in (doc.get("outgoing") or [])
            ],
            "incoming_relations": [
                g.get("relation") for g in (doc.get("incoming") or [])
            ],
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
