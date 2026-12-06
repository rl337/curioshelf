"""Completeness queries + facet board helpers (GA-02 / GA-UX-02) — injectable."""

from __future__ import annotations

from typing import Any, Protocol

from curioshelf.project_kinds import ProjectKinds

# Product empty-state next actions (OBJ-9) — not test strings.
FACET_NEXT_ACTION = {
    "below_final": "generate candidates or promote after verify",
    "missing_required_state": "create entity states or import artifacts",
    "stale": "regenerate --stale or review pinned cells",
    "pinned_stale": "force regenerate or clear pin after review",
    "needs_review": "open contact sheet or listening review",
}


class CompletenessService(Protocol):
    def query(
        self,
        kinds: ProjectKinds,
        *,
        kind: str | None = None,
        below: str | None = None,
        missing_state: str | None = None,
    ) -> dict[str, Any]:
        ...

    def facets(self, kinds: ProjectKinds) -> dict[str, Any]:
        ...

    def next_action(self, facet: str, *, empty: bool) -> str | None:
        ...


class DefaultCompletenessService:
    """Default completeness implementation bound by CurioShelfConfig."""

    def facets(self, kinds: ProjectKinds) -> dict[str, Any]:
        return self.query(kinds)["facets"]

    def next_action(self, facet: str, *, empty: bool) -> str | None:
        if not empty:
            return None
        if facet not in FACET_NEXT_ACTION:
            return "declare kinds or import a host manifest"
        return FACET_NEXT_ACTION[facet]

    def query(
        self,
        kinds: ProjectKinds,
        *,
        kind: str | None = None,
        below: str | None = None,
        missing_state: str | None = None,
    ) -> dict[str, Any]:
        ladder = list(kinds.status_ladder)
        below_idx = ladder.index(below) if below and below in ladder else None
        final = ladder[-1] if ladder else "final"
        final_idx = ladder.index(final) if final in ladder else None

        ids: list[str] = []
        rows: list[dict[str, Any]] = []
        facets: dict[str, Any] = {
            "below_final": 0,
            "missing_required_state": 0,
            "stale": 0,
            "pinned_stale": 0,
            "needs_review": 0,
            "by_kind": {kid: 0 for kid in kinds.kind_ids()},
        }

        for ent in kinds.entities.values():
            tmpl = kinds.templates.get(ent.kind)
            if tmpl is None:
                continue
            summary = kinds.entity_summary(ent.id) or {}
            missing = list(summary.get("missing_states") or [])
            status_idx = ladder.index(ent.status) if ent.status in ladder else -1
            pinned = bool((ent.metadata or {}).get("pinned"))
            stale = bool((ent.metadata or {}).get("stale"))
            needs_review = bool((ent.metadata or {}).get("needs_review"))

            if missing:
                facets["missing_required_state"] += 1
            if final_idx is not None and status_idx < final_idx:
                facets["below_final"] += 1
            if stale and not pinned:
                facets["stale"] += 1
            if stale and pinned:
                facets["pinned_stale"] += 1
            if needs_review:
                facets["needs_review"] += 1
            if ent.kind in facets["by_kind"]:
                facets["by_kind"][ent.kind] += 1

            if kind and ent.kind != kind:
                continue
            if missing_state and missing_state not in missing:
                continue
            if below_idx is not None and status_idx >= below_idx:
                continue

            ids.append(ent.id)
            rows.append(
                {
                    "id": ent.id,
                    "kind": ent.kind,
                    "status": ent.status,
                    "missing_states": missing,
                    "complete": not missing,
                    "pinned": pinned,
                    "stale": stale,
                }
            )

        return {
            "ok": True,
            "kind": kind,
            "below": below,
            "missing_state": missing_state,
            "ids": ids,
            "rows": rows,
            "count": len(ids),
            "facets": facets,
        }
