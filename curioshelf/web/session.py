"""Process-wide application session for the web server.

One ``CurioShelfApplicationImpl`` per server process. Agents and the browser
share the same in-memory project/CMS state — that is intentional for
instrumentation (tests drive the same API the UI uses).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from curioshelf.app_impl.application_impl import CurioShelfApplicationImpl
from curioshelf.projects import ProjectMetadata


@dataclass
class WebSession:
    app: CurioShelfApplicationImpl = field(default_factory=CurioShelfApplicationImpl)
    default_projects_root: Path = field(
        default_factory=lambda: Path.home() / "CurioShelfProjects"
    )
    _desk: Any = field(default=None, repr=False, compare=False)
    # set when the server is fixed to one project: path-taking CMS routes then ignore any path the client sends
    fixed_project: Path | None = None

    @property
    def desk(self) -> Any:
        """Injected ``StudioDesk`` — shared by HTTP, host clients, and harness.

        Composition root: ``curioshelf.di.inject_studio_desk`` (never constructed
        ad-hoc from adapters).
        """
        if self._desk is None:
            from curioshelf.di import inject_studio_desk

            self._desk = inject_studio_desk(self)
        return self._desk

    def status(self) -> dict[str, Any]:
        from curioshelf.web.graph import cms_info

        st = self.app.get_project_status()
        counts = self.app.get_asset_counts() if self.app.is_project_loaded() else {
            "sources": 0,
            "objects": 0,
            "templates": 0,
            "slices": 0,
        }
        cms = cms_info(self)
        return {
            "project": st,
            "counts": counts,
            "cms_open": self.app.is_cms_open(),
            "cms": cms,
            "studio": self.desk.observe(),
            "ui_state": self.app.get_ui_state() if self.app.is_project_loaded() else {},
            "project_path": str(self.app.current_project_path)
            if self.app.current_project_path
            else None,
            "fixed": self.fixed_project is not None,
        }

    def sources(self) -> list[dict[str, Any]]:
        if not self.app.asset_manager:
            return []
        return [s.to_dict() for s in self.app.get_sources()]

    def objects(self) -> list[dict[str, Any]]:
        if not self.app.asset_manager:
            return []
        out = []
        for obj in self.app.get_objects():
            d = obj.to_dict()
            tmpl = None
            if obj.template_name and self.app.asset_manager:
                tmpl = self.app.asset_manager.templates.get(obj.template_name)
            d["missing_views"] = obj.get_missing_views(tmpl) if tmpl else []
            d["completeness"] = (
                self.app.asset_manager.get_object_completeness(obj.id)
                if self.app.asset_manager
                else {}
            )
            out.append(d)
        return out

    def templates(self) -> list[dict[str, Any]]:
        if not self.app.asset_manager:
            return []
        return [t.to_dict() for t in self.app.get_templates()]

    def create_project(
        self,
        name: str,
        *,
        path: str | None = None,
        author: str = "",
        description: str = "",
        mode: str = "game",
        universe_id: str | None = None,
    ) -> dict[str, Any]:
        root = Path(path) if path else self.default_projects_root / name
        meta = ProjectMetadata(name=name, author=author, description=description)
        ok = self.app.create_project(root, meta)
        if ok and self.app.current_project_path:
            # Persist mode into curioshelf.json when present
            cfg = self.app.current_project_path / "curioshelf.json"
            if cfg.is_file():
                import json

                data = json.loads(cfg.read_text(encoding="utf-8"))
                data["mode"] = mode
                if universe_id:
                    data["universe_id"] = universe_id
                cfg.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return {"ok": ok, **self.status()}

    def load_project(self, path: str) -> dict[str, Any]:
        ok = self.app.load_project(Path(path))
        return {"ok": ok, **self.status()}

    def create_template(
        self,
        name: str,
        *,
        description: str = "",
        required_views: list[str] | None = None,
    ) -> dict[str, Any]:
        views = required_views or ["front", "back"]
        if not self.app.is_project_loaded() or not self.app.asset_manager:
            return {"ok": False, "error": "no project loaded", **self.status()}
        self.app.asset_manager.add_template(
            name=name,
            description=description or f"Template: {name}",
            required_views=views,
        )
        self.app._update_application_state()  # noqa: SLF001 — shared state refresh
        self.app.emit_event("template_created", {"template_name": name})
        return {"ok": True, **self.status(), "templates": self.templates()}

    def assign_template(self, object_id: str, template_name: str) -> dict[str, Any]:
        if not self.app.asset_manager:
            return {"ok": False, "error": "no project loaded"}
        obj = self.app.asset_manager.objects.get(object_id)
        if not obj:
            return {"ok": False, "error": f"unknown object {object_id}"}
        if template_name not in self.app.asset_manager.templates:
            return {"ok": False, "error": f"unknown template {template_name}"}
        obj.template_name = template_name
        self.app.emit_event(
            "template_assigned", {"object_id": object_id, "template_name": template_name}
        )
        return {"ok": True, "objects": self.objects()}


_SESSION: WebSession | None = None


def get_session() -> WebSession:
    global _SESSION
    if _SESSION is None:
        _SESSION = WebSession()
    return _SESSION


def reset_session() -> WebSession:
    """Replace the process session (tests)."""
    global _SESSION
    _SESSION = WebSession()
    return _SESSION
