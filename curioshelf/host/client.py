"""Installable headless client — local path transport (GA-11)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from curioshelf.cms.spec import EXIT_ERROR, EXIT_OK, EXIT_USAGE
from curioshelf.web.session import WebSession, reset_session


class HeadlessClient:
    """Python client for tools/jobs against a local project path (no PySide6).

    Same StudioDesk verbs as the browser; ``--json``-shaped dicts with ``code``.
    """

    def __init__(
        self,
        *,
        project_path: str | Path | None = None,
        session: WebSession | None = None,
    ) -> None:
        if session is None:
            self.session = reset_session()
        else:
            self.session = session
        self.desk = self.session.desk
        self.project_path = Path(project_path) if project_path else None
        if self.project_path is not None:
            self.desk.do("open_project", path=str(self.project_path))

    def tools(self, *, group: str | None = None) -> dict[str, Any]:
        return _json(self.desk.do("list_tools", group=group))

    def run_tool(self, name: str, **params: Any) -> dict[str, Any]:
        return _json(self.desk.do("run_tool", name=name, params=params))

    def submit_job(self, tool: str, **params: Any) -> dict[str, Any]:
        return _json(self.desk.do("submit_job", tool=tool, params=params))

    def get_job(self, job_id: str) -> dict[str, Any]:
        return _json(self.desk.do("get_job", job_id=job_id))

    def list_jobs(self, **filters: Any) -> dict[str, Any]:
        return _json(self.desk.do("list_jobs", **filters))

    # --- M7: acquire + bind (Pale Blue Dot / host path) -----------------------

    def ingest_bytes(self, **params: Any) -> dict[str, Any]:
        """Upload / handmade bytes into a bound cell."""
        return _json(self.desk.do("ingest_bytes", **params))

    def produce_cell(self, **params: Any) -> dict[str, Any]:
        """Text-to-image N takes (intermediates by default when n>1)."""
        return _json(self.desk.do("produce_cell", **params))

    def img2img(self, **params: Any) -> dict[str, Any]:
        """Image-to-image redraw from a source raster into a bound cell."""
        return _json(self.desk.do("img2img", **params))

    def join_artifacts(self, **params: Any) -> dict[str, Any]:
        """Compose digests (hstrip / concat) and bind the result as the asset."""
        return _json(self.desk.do("join_artifacts", **params))

    def attach_digest(self, **params: Any) -> dict[str, Any]:
        """Associate an existing CAS digest with a cell binding."""
        return _json(self.desk.do("attach_digest", **params))

    def commit_artifact(self, **params: Any) -> dict[str, Any]:
        """Low-level: put bytes and bind (shared commit path)."""
        return _json(self.desk.do("commit_artifact", **params))

    # --- M8: scene3d ----------------------------------------------------------

    def ensure_scene3d_kinds(self, **params: Any) -> dict[str, Any]:
        return _json(self.desk.do("ensure_scene3d_kinds", **params))

    def create_material(self, **params: Any) -> dict[str, Any]:
        return _json(self.desk.do("create_material", **params))

    def create_mesh(self, **params: Any) -> dict[str, Any]:
        return _json(self.desk.do("create_mesh", **params))

    def create_textured_mesh(self, **params: Any) -> dict[str, Any]:
        return _json(self.desk.do("create_textured_mesh", **params))

    def create_compound(self, **params: Any) -> dict[str, Any]:
        return _json(self.desk.do("create_compound", **params))

    def render_preview(self, **params: Any) -> dict[str, Any]:
        """Render material/mesh/textured_mesh/compound preview into bound tip."""
        return _json(self.desk.do("render_preview", **params))


def _json(res: dict[str, Any]) -> dict[str, Any]:
    ok = bool(res.get("ok"))
    code = (
        EXIT_OK
        if ok
        else (EXIT_USAGE if "unknown" in str(res.get("error") or "") else EXIT_ERROR)
    )
    return {
        "ok": ok,
        "code": code,
        "data": {k: v for k, v in res.items() if k not in {"observe", "ok"}},
        "error": res.get("error"),
    }
