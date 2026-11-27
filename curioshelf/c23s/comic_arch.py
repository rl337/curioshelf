"""Comic issue/page architecture artifacts (CM-IA / CM-PA / CM-RD / CM-CP)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from curioshelf.c23s import cas
from curioshelf.c23s.authz import AuthzError, Principal
from curioshelf.c23s.store import _uid, row_to_dict


class ComicArchMixin:
    """Mixed into C23s."""

    def _conn(self) -> sqlite3.Connection:
        raise NotImplementedError

    def _require_comic(self, principal: Principal) -> None:
        if not (
            principal.can("propose", "comic") or principal.can("approve", "comic")
        ):
            raise AuthzError(f"{principal.id} cannot author comic architecture")

    def put_comic_artifact(
        self,
        principal: Principal,
        *,
        kind: str,
        payload: dict[str, Any],
        bible_ref: str,
        depends_on: list[str] | None = None,
        blob: bytes | None = None,
    ) -> dict[str, Any]:
        """Store architecture JSON as CAS-backed artifact under comic jurisdiction."""
        self._require_comic(principal)
        if self.get_release(bible_ref) is None:  # type: ignore[attr-defined]
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"unknown bible_ref {bible_ref}")
        data = blob if blob is not None else json.dumps(payload, sort_keys=True).encode()
        digest = cas.put_bytes(data)
        return self.register_artifact(  # type: ignore[attr-defined]
            principal,
            kind=kind,
            blob_hash=digest,
            jurisdiction="comic",
            bible_ref=bible_ref,
            depends_on=depends_on or [],
            meta=payload,
        )

    def author_series_architecture(
        self, principal: Principal, *, bible_ref: str, event_ids: list[str]
    ) -> dict[str, Any]:
        """CM-IA-01"""
        return self.put_comic_artifact(
            principal,
            kind="SeriesArchitecture",
            bible_ref=bible_ref,
            payload={"event_ids": event_ids},
        )

    def author_pacing_constraints(
        self,
        principal: Principal,
        *,
        bible_ref: str,
        must_land: list[str],
        must_not_spoil: list[str],
        series_artifact_id: str,
    ) -> dict[str, Any]:
        """CM-IA-02"""
        return self.put_comic_artifact(
            principal,
            kind="PacingConstraints",
            bible_ref=bible_ref,
            depends_on=[series_artifact_id],
            payload={
                "must_land": must_land,
                "must_not_spoil": must_not_spoil,
                "disclosure": True,
            },
        )

    def lock_issue_architecture(
        self,
        principal: Principal,
        *,
        bible_ref: str,
        series_artifact_id: str,
        event_ids: list[str],
        page_budget: int,
        series_event_ids: list[str],
    ) -> dict[str, Any]:
        """CM-IA-03 — orphan events rejected."""
        orphans = [e for e in event_ids if e not in series_event_ids]
        if orphans:
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"orphan events not in series map: {orphans}")
        return self.put_comic_artifact(
            principal,
            kind="IssueArchitecture",
            bible_ref=bible_ref,
            depends_on=[series_artifact_id],
            payload={
                "event_ids": event_ids,
                "page_budget": page_budget,
                "bible_ref": bible_ref,
            },
        )

    def check_arc_continuity(
        self,
        principal: Principal,
        *,
        issue_id: str,
        breaks_promises: list[str],
    ) -> dict[str, Any] | None:
        """CM-IA-04 — record editorial conflict if I01 breaks I02 promises."""
        self._require_comic(principal)
        if not breaks_promises:
            return None
        # Comic principals record editorial conflicts without visual_dev propose.
        from curioshelf.c23s.api import C23sError

        cid = _uid("cf")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO conflicts(
                  conflict_id, status, participants_json, payload_json
                ) VALUES (?, 'queued', ?, ?)
                """,
                (
                    cid,
                    json.dumps([issue_id, *breaks_promises]),
                    json.dumps({"kind": "editorial_arc", "breaks": breaks_promises}),
                ),
            )
            row = conn.execute(
                "SELECT * FROM conflicts WHERE conflict_id=?", (cid,)
            ).fetchone()
        if not row:
            raise C23sError("failed to record editorial conflict")
        return row_to_dict(row)

    def emit_page_plan(
        self,
        principal: Principal,
        *,
        bible_ref: str,
        issue_artifact_id: str,
        pages: list[str],
    ) -> dict[str, Any]:
        """CM-PA-01"""
        return self.put_comic_artifact(
            principal,
            kind="PagePlan",
            bible_ref=bible_ref,
            depends_on=[issue_artifact_id],
            payload={"pages": pages, "depends_on": issue_artifact_id},
        )

    def store_page_architecture(
        self,
        principal: Principal,
        *,
        bible_ref: str,
        page_id: str,
        reading_order: list[str],
        lettering_safe: dict[str, Any],
        page_plan_id: str,
    ) -> dict[str, Any]:
        """CM-PA-02"""
        return self.put_comic_artifact(
            principal,
            kind="PageArchitecture",
            bible_ref=bible_ref,
            depends_on=[page_plan_id],
            payload={
                "page_id": page_id,
                "reading_order": reading_order,
                "lettering_safe": lettering_safe,
            },
        )

    def store_lettering_plan(
        self,
        principal: Principal,
        *,
        bible_ref: str,
        page_arch_id: str,
        shown: list[str],
        said: list[str],
        disclosure_ok: bool,
    ) -> dict[str, Any]:
        """CM-PA-03 — reject late-reveal leak."""
        if not disclosure_ok:
            from curioshelf.c23s.api import C23sError

            raise C23sError("late-reveal leak in lettering (CM-PA-03)")
        return self.put_comic_artifact(
            principal,
            kind="LetteringPlan",
            bible_ref=bible_ref,
            depends_on=[page_arch_id],
            payload={"shown": shown, "said": said},
        )

    def layout_gate(
        self, principal: Principal, *, errors: list[str]
    ) -> None:
        """CM-PA-05 — no render until green."""
        self._require_comic(principal)
        if errors:
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"layout gate failed: {errors}")

    def assemble_pdf(
        self,
        principal: Principal,
        *,
        bible_ref: str,
        panel_artifact_ids: list[str],
        lettering_plan_id: str | None = None,
        print_geometry_ok: bool = True,
    ) -> dict[str, Any]:
        """CM-RD-02 / VD-08 — fail closed on missing/stale blobs; print gate."""
        self._require_comic(principal)
        if not print_geometry_ok:
            from curioshelf.c23s.api import C23sError

            raise C23sError("print gate geometry failed (CM-RD-02)")
        with self._conn() as conn:
            for aid in panel_artifact_ids:
                row = conn.execute(
                    "SELECT * FROM artifacts WHERE artifact_id=?", (aid,)
                ).fetchone()
                if not row:
                    from curioshelf.c23s.api import C23sError

                    raise C23sError(f"PDF assembly CAS miss: {aid}")
                if int(row["stale"] or 0):
                    from curioshelf.c23s.api import C23sError

                    raise C23sError(f"PDF assembly stale artifact: {aid}")
                if row["blob_hash"] and not cas.exists(row["blob_hash"]):
                    from curioshelf.c23s.api import C23sError

                    raise C23sError(f"PDF assembly blob missing: {row['blob_hash']}")
            if lettering_plan_id:
                lp = conn.execute(
                    "SELECT * FROM artifacts WHERE artifact_id=?",
                    (lettering_plan_id,),
                ).fetchone()
                if not lp:
                    from curioshelf.c23s.api import C23sError

                    raise C23sError(f"LetteringPlan missing: {lettering_plan_id}")
        deps = list(panel_artifact_ids)
        if lettering_plan_id:
            deps.append(lettering_plan_id)
        pdf_bytes = b"%PDF-fake:" + ",".join(deps).encode()
        digest = cas.put_bytes(pdf_bytes)
        return self.register_artifact(  # type: ignore[attr-defined]
            principal,
            kind="IssuePDF",
            blob_hash=digest,
            jurisdiction="comic",
            bible_ref=bible_ref,
            depends_on=deps,
            meta={"panels": panel_artifact_ids, "lettering_plan_id": lettering_plan_id},
        )

    def render_inputs_ok(
        self, principal: Principal, *, lock_method: str
    ) -> None:
        """CM-RD-01 — soft_ref geometry rejected for locked settings."""
        self._require_comic(principal)
        from curioshelf.c23s.api import validate_geometry_lock_method

        validate_geometry_lock_method(lock_method)
