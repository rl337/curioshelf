"""C23s repository API — principals only (R-FOUND-5)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curioshelf.c23s import cas
from curioshelf.c23s import paths as c23s_paths
from curioshelf.c23s.authz import AuthzError, Principal
from curioshelf.c23s.claims import ClaimsMixin
from curioshelf.c23s.comic_arch import ComicArchMixin
from curioshelf.c23s.convergence import ConvergenceMixin
from curioshelf.c23s.editorial import EditorialMixin
from curioshelf.c23s.narrative import NarrativeMixin
from curioshelf.c23s.store import C23sStore, _uid, row_to_dict
from curioshelf.c23s.workflows import WorkflowsMixin


class C23sError(ValueError):
    pass


# XT-05 required aspects checklist
XT_REQUIRED_ASPECTS = (
    "cast",
    "location",
    "prop",
    "time",
    "relationship",
    "revelation",
    "contradiction",
)

# VD-10 / R-DIR-4 — soft-ref and prompt-only cannot APPROVE setting geometry.
_FORBIDDEN_GEOMETRY_LOCK = frozenset(
    {
        "soft_ref",
        "soft_ref_edit",
        "prompt_only",
        "edit_multi_ref",
    }
)


def validate_geometry_lock_method(lock_method: str) -> None:
    """Raise C23sError if lock_method cannot approve setting topology."""
    key = lock_method.strip().lower().replace("-", "_")
    if key in _FORBIDDEN_GEOMETRY_LOCK or key.startswith("soft_ref"):
        raise C23sError(
            f"lock_method {lock_method!r} rejected for geometry lock (VD-10)"
        )


@dataclass
class C23s(
    ClaimsMixin,
    EditorialMixin,
    WorkflowsMixin,
    ConvergenceMixin,
    NarrativeMixin,
    ComicArchMixin,
):
    """Thin in-process c23s CMS. Pass a temp store in tests."""

    store: C23sStore

    def _conn(self) -> sqlite3.Connection:
        return self.store.connect()

    def repository(self) -> Any:
        """Versioned core over this store (development/design-cms-versioned-core.md).

        Canonical records live here; the mutable tables below are a checkout of one ref.
        """
        from curioshelf.c23s.vcs import Repository

        return Repository(self.store)

    # --- VD-09: no raw SQL surface on the API ---

    def raw_sql(self, *_args: Any, **_kwargs: Any) -> None:
        """Intentionally unsupported (VD-09)."""
        raise C23sError("raw SQL denied — use C23s methods (VD-09)")

    # --- entities / placement (VW-PL-*, EA-*) ---

    def upsert_entity(
        self,
        principal: Principal,
        *,
        entity_id: str,
        kind: str,
        significance_tier: str = "supporting",
        display_name: str | None = None,
        aliases: list[str] | None = None,
    ) -> dict[str, Any]:
        principal.require("propose", "shared_knowledge")
        if kind not in self.ENTITY_KINDS:
            raise C23sError(f"unsupported entity kind {kind!r}")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO entities(entity_id, kind, significance_tier, display_name, aliases_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(entity_id) DO UPDATE SET
                  kind=excluded.kind,
                  significance_tier=excluded.significance_tier,
                  display_name=COALESCE(excluded.display_name, entities.display_name),
                  aliases_json=excluded.aliases_json
                """,
                (
                    entity_id,
                    kind,
                    significance_tier,
                    display_name or entity_id,
                    json.dumps(aliases or []),
                ),
            )
            row = conn.execute(
                "SELECT * FROM entities WHERE entity_id=?", (entity_id,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def add_state(
        self,
        principal: Principal,
        *,
        entity_id: str,
        label: str,
        state_id: str | None = None,
        event_id: str | None = None,
        rationale: str | None = None,
        continuity_significant: bool = True,
        reveal_order: int | None = None,
    ) -> dict[str, Any]:
        principal.require("propose", "shared_knowledge")
        sid = state_id or _uid("state")
        with self._conn() as conn:
            ent = conn.execute(
                "SELECT 1 FROM entities WHERE entity_id=?", (entity_id,)
            ).fetchone()
            if not ent:
                raise C23sError(f"unknown entity {entity_id}")
            if not event_id and not rationale:
                raise C23sError("state requires event_id or rationale (VW-PL-02)")
            conn.execute(
                """
                INSERT INTO entity_states(
                  state_id, entity_id, label, event_id, rationale,
                  continuity_significant, reveal_order
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    entity_id,
                    label,
                    event_id,
                    rationale,
                    1 if continuity_significant else 0,
                    reveal_order,
                ),
            )
            row = conn.execute(
                "SELECT * FROM entity_states WHERE state_id=?", (sid,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def ensure_state(
        self,
        principal: Principal,
        *,
        entity_id: str,
        label: str,
        event_id: str | None = None,
        rationale: str | None = None,
        continuity_significant: bool = True,
        reveal_order: int | None = None,
    ) -> dict[str, Any]:
        """Idempotent VG-05/EA-03 state by (entity_id, label) — no duplicate timeline rows."""
        principal.require("propose", "shared_knowledge")
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT * FROM entity_states
                WHERE entity_id=? AND label=?
                ORDER BY rowid ASC LIMIT 1
                """,
                (entity_id, label),
            ).fetchone()
        if row:
            existing = row_to_dict(row)
            # Soft-update reveal/rationale/event when caller supplies richer data
            updates: list[str] = []
            vals: list[Any] = []
            if reveal_order is not None and existing.get("reveal_order") is None:
                updates.append("reveal_order=?")
                vals.append(reveal_order)
            if event_id and not existing.get("event_id"):
                updates.append("event_id=?")
                vals.append(event_id)
            if rationale and (
                not existing.get("rationale")
                or str(existing.get("rationale") or "").startswith("ingest from")
            ):
                updates.append("rationale=?")
                vals.append(rationale)
            if updates:
                vals.append(existing["state_id"])
                with self._conn() as conn:
                    conn.execute(
                        f"UPDATE entity_states SET {', '.join(updates)} WHERE state_id=?",
                        vals,
                    )
                return self.get_state(existing["state_id"]) or existing  # type: ignore[return-value]
            return existing  # type: ignore[return-value]
        return self.add_state(
            principal,
            entity_id=entity_id,
            label=label,
            event_id=event_id,
            rationale=rationale,
            continuity_significant=continuity_significant,
            reveal_order=reveal_order,
        )

    def place_cell(
        self,
        principal: Principal,
        *,
        entity_id: str,
        state_id: str,
        work_order_id: str | None = None,
    ) -> dict[str, Any]:
        """VW-PL-03/04 / EA-04: create LockMatrixCell + unresolved CreativeQuestion."""
        principal.require("propose", "shared_knowledge")
        cell_id = f"cell:{entity_id}:{state_id}"
        qid = _uid("q")
        with self._conn() as conn:
            st = conn.execute(
                "SELECT * FROM entity_states WHERE state_id=? AND entity_id=?",
                (state_id, entity_id),
            ).fetchone()
            if not st:
                raise C23sError("entity/state pair missing — place entity+state first")
            if not int(st["continuity_significant"]):
                raise C23sError(
                    "insignificant state cannot create LockMatrixCell (EA-04)"
                )
            conn.execute(
                """
                INSERT INTO questions(question_id, cell_id, status, payload_json)
                VALUES (?, ?, 'unresolved', ?)
                """,
                (qid, cell_id, json.dumps({"entity_id": entity_id, "state_id": state_id})),
            )
            conn.execute(
                """
                INSERT INTO cells(cell_id, entity_id, state_id, status, question_id)
                VALUES (?, ?, ?, 'unresolved', ?)
                ON CONFLICT(entity_id, state_id) DO UPDATE SET
                  status='unresolved', question_id=excluded.question_id
                """,
                (cell_id, entity_id, state_id, qid),
            )
            if work_order_id:
                conn.execute(
                    """
                    UPDATE work_orders
                    SET status='placed', entity_id=?, state_id=?, question_id=?
                    WHERE work_order_id=?
                    """,
                    (entity_id, state_id, qid, work_order_id),
                )
            cell = conn.execute(
                "SELECT * FROM cells WHERE cell_id=?", (cell_id,)
            ).fetchone()
            q = conn.execute(
                "SELECT * FROM questions WHERE question_id=?", (qid,)
            ).fetchone()
        return {"cell": row_to_dict(cell), "question": row_to_dict(q)}

    # EA-16 / VG-03a / INH-04 — directed story & containment relations
    STORY_EDGE_RELATIONS = frozenset(
        {
            "contains",
            "contributes_to",
            "hosts",
            "scene_plays_in",
            "appears_in",
            "located_in",
            "inherits",
            "palette_exception",
        }
    )
    STORY_EDGE_ENDPOINT_KINDS = frozenset(
        {"entity", "partition", "event", "artifact", "cell", "palette"}
    )
    ENTITY_KINDS = frozenset(
        {
            "character",
            "setting",
            "location",  # EA-11 / fixtures alias for place-like settings
            "prop",
            "group",
            "system",
            "biome",
            "geography",
            "other",
        }
    )

    @staticmethod
    def _story_edge_view(row: dict[str, Any] | None) -> dict[str, Any] | None:
        """Project DB row → StoryEdge schema (decoded via/meta)."""
        if row is None:
            return None
        out = dict(row)
        via_raw = out.pop("via_partition_ids_json", None)
        meta_raw = out.pop("meta_json", None)
        if "via_partition_ids" not in out:
            out["via_partition_ids"] = (
                json.loads(via_raw) if isinstance(via_raw, str) else (via_raw or [])
            )
        if "meta" not in out:
            out["meta"] = (
                json.loads(meta_raw) if isinstance(meta_raw, str) else (meta_raw or {})
            )
        return out

    def wire_story_edge(
        self,
        principal: Principal,
        *,
        from_kind: str,
        from_id: str,
        to_kind: str,
        to_id: str,
        relation: str,
        via_partition_ids: list[str] | None = None,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """VW-PL-03 / EA-16 — upsert a story/containment/inheritance edge."""
        principal.require("propose", "shared_knowledge")
        if relation not in self.STORY_EDGE_RELATIONS:
            raise C23sError(f"unsupported story edge relation {relation!r}")
        if from_kind not in self.STORY_EDGE_ENDPOINT_KINDS:
            raise C23sError(f"bad from_kind {from_kind!r}")
        if to_kind not in self.STORY_EDGE_ENDPOINT_KINDS:
            raise C23sError(f"bad to_kind {to_kind!r}")
        via = list(dict.fromkeys(via_partition_ids or []))
        meta_obj = meta or {}
        with self._conn() as conn:
            existing = conn.execute(
                """
                SELECT edge_id FROM story_edges
                WHERE from_kind=? AND from_id=? AND to_kind=? AND to_id=? AND relation=?
                """,
                (from_kind, from_id, to_kind, to_id, relation),
            ).fetchone()
            if existing:
                eid = existing["edge_id"]
                # Merge via partitions
                prev = conn.execute(
                    "SELECT via_partition_ids_json, meta_json FROM story_edges WHERE edge_id=?",
                    (eid,),
                ).fetchone()
                prev_via = json.loads(prev["via_partition_ids_json"] or "[]") if prev else []
                prev_meta = json.loads(prev["meta_json"] or "{}") if prev else {}
                merged_via = list(dict.fromkeys([*prev_via, *via]))[:32]
                merged_meta = {**prev_meta, **meta_obj}
                conn.execute(
                    """
                    UPDATE story_edges
                    SET via_partition_ids_json=?, meta_json=?
                    WHERE edge_id=?
                    """,
                    (json.dumps(merged_via), json.dumps(merged_meta), eid),
                )
            else:
                eid = _uid("edge")
                conn.execute(
                    """
                    INSERT INTO story_edges(
                      edge_id, from_kind, from_id, to_kind, to_id, relation,
                      via_partition_ids_json, meta_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        eid,
                        from_kind,
                        from_id,
                        to_kind,
                        to_id,
                        relation,
                        json.dumps(via),
                        json.dumps(meta_obj),
                    ),
                )
            row = conn.execute(
                "SELECT * FROM story_edges WHERE edge_id=?", (eid,)
            ).fetchone()
        return self._story_edge_view(row_to_dict(row))  # type: ignore[return-value]

    def list_story_edges(
        self,
        *,
        entity_id: str | None = None,
        relation: str | None = None,
        from_id: str | None = None,
        to_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List story edges; filter by endpoint entity id and/or relation."""
        clauses: list[str] = []
        args: list[Any] = []
        if relation:
            clauses.append("relation=?")
            args.append(relation)
        if from_id:
            clauses.append("from_id=?")
            args.append(from_id)
        if to_id:
            clauses.append("to_id=?")
            args.append(to_id)
        if entity_id:
            clauses.append(
                "((from_kind='entity' AND from_id=?) OR (to_kind='entity' AND to_id=?))"
            )
            args.extend([entity_id, entity_id])
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT * FROM story_edges{where} ORDER BY relation, from_id, to_id",
                args,
            ).fetchall()
        return [
            self._story_edge_view(row_to_dict(r))  # type: ignore[misc]
            for r in rows
        ]

    def inheritance_parents_for_setting(self, setting_slug: str) -> dict[str, Any]:
        """INH-04 / EA-16 — geography + biome parents a setting inherits from."""
        geos: list[str] = []
        biomes: list[str] = []
        for e in self.list_story_edges(entity_id=setting_slug):
            rel = e.get("relation")
            if e.get("to_kind") == "entity" and e.get("to_id") == setting_slug:
                if rel == "contains" and e.get("from_kind") == "entity":
                    # geography contains setting — look up parent kind
                    parent = self.get_entity(str(e.get("from_id")))
                    if parent and parent.get("kind") == "geography":
                        geos.append(str(e["from_id"]))
                    elif parent and parent.get("kind") == "biome":
                        biomes.append(str(e["from_id"]))
                if rel == "contributes_to" and e.get("from_kind") == "entity":
                    biomes.append(str(e["from_id"]))
            if (
                rel == "inherits"
                and e.get("from_kind") == "entity"
                and e.get("from_id") == setting_slug
                and e.get("to_kind") == "entity"
            ):
                parent = self.get_entity(str(e.get("to_id")))
                if parent and parent.get("kind") == "geography":
                    geos.append(str(e["to_id"]))
                elif parent and parent.get("kind") == "biome":
                    biomes.append(str(e["to_id"]))
            if (
                rel == "located_in"
                and e.get("from_id") == setting_slug
                and e.get("to_kind") == "entity"
            ):
                geos.append(str(e["to_id"]))
        return {
            "setting_slug": setting_slug,
            "geography_slugs": list(dict.fromkeys(geos)),
            "biome_slugs": list(dict.fromkeys(biomes)),
        }

    def seed_containment_edges_from_spine(
        self,
        principal: Principal,
        spine: dict[str, Any],
    ) -> dict[str, Any]:
        """EA-16 — persist VG-03a containment edges into story_edges."""
        principal.require("propose", "shared_knowledge")
        edges_in = [e for e in (spine.get("edges") or []) if isinstance(e, dict)]
        scenes = {
            str(s.get("scene_id")): s
            for s in (spine.get("scenes") or [])
            if isinstance(s, dict) and s.get("scene_id")
        }
        written = 0
        for raw in edges_in:
            parent_kind = str(raw.get("parent_kind") or "")
            child_kind = str(raw.get("child_kind") or "")
            parent_id = str(raw.get("parent_id") or "")
            child_id = str(raw.get("child_id") or "")
            via = [str(x) for x in (raw.get("via_scene_ids") or []) if x]
            if not parent_id or not child_id:
                continue
            if parent_kind == "geography" and child_kind in {"setting", "biome"}:
                self.wire_story_edge(
                    principal,
                    from_kind="entity",
                    from_id=parent_id,
                    to_kind="entity",
                    to_id=child_id,
                    relation="contains",
                    via_partition_ids=via,
                )
                if child_kind == "setting":
                    self.wire_story_edge(
                        principal,
                        from_kind="entity",
                        from_id=child_id,
                        to_kind="entity",
                        to_id=parent_id,
                        relation="located_in",
                        via_partition_ids=via,
                    )
                written += 1
            elif parent_kind == "biome" and child_kind == "setting":
                self.wire_story_edge(
                    principal,
                    from_kind="entity",
                    from_id=parent_id,
                    to_kind="entity",
                    to_id=child_id,
                    relation="contributes_to",
                    via_partition_ids=via,
                )
                self.wire_story_edge(
                    principal,
                    from_kind="entity",
                    from_id=child_id,
                    to_kind="entity",
                    to_id=parent_id,
                    relation="inherits",
                    via_partition_ids=via,
                )
                written += 1
            elif parent_kind == "setting" and child_kind == "character":
                self.wire_story_edge(
                    principal,
                    from_kind="entity",
                    from_id=parent_id,
                    to_kind="entity",
                    to_id=child_id,
                    relation="hosts",
                    via_partition_ids=via,
                )
                for sid in via:
                    self.wire_story_edge(
                        principal,
                        from_kind="entity",
                        from_id=child_id,
                        to_kind="partition",
                        to_id=sid,
                        relation="appears_in",
                        via_partition_ids=[sid],
                    )
                written += 1

        # scene partition → setting
        for scene_id, scene in scenes.items():
            setting = str(scene.get("setting_slug") or "")
            if not setting:
                continue
            self.wire_story_edge(
                principal,
                from_kind="partition",
                from_id=scene_id,
                to_kind="entity",
                to_id=setting,
                relation="scene_plays_in",
                via_partition_ids=[scene_id],
                meta={"slugline": scene.get("slugline"), "int_ext": scene.get("int_ext")},
            )
            written += 1
        return {"ok": True, "edges_touched": written, "story": "EA-16"}

    def list_entities(self, *, kind: str | None = None) -> list[dict[str, Any]]:
        """Return checkout ``entities`` rows (after ``checkout``), optional kind filter."""
        with self._conn() as conn:
            if kind:
                rows = conn.execute(
                    "SELECT * FROM entities WHERE kind=? ORDER BY kind, entity_id",
                    (kind,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM entities ORDER BY kind, entity_id"
                ).fetchall()
        return [row_to_dict(r) for r in rows]  # type: ignore[misc]

    def get_entity(self, entity_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            return row_to_dict(
                conn.execute(
                    "SELECT * FROM entities WHERE entity_id=?", (entity_id,)
                ).fetchone()
            )

    def get_state(self, state_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            return row_to_dict(
                conn.execute(
                    "SELECT * FROM entity_states WHERE state_id=?", (state_id,)
                ).fetchone()
            )

    def list_entity_states(self, entity_id: str) -> list[dict[str, Any]]:
        """Return entity_states for an entity (VG-05 timeline), ordered by reveal then insert."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM entity_states
                WHERE entity_id=?
                ORDER BY
                  CASE WHEN reveal_order IS NULL THEN 1 ELSE 0 END,
                  reveal_order ASC,
                  rowid ASC
                """,
                (entity_id,),
            ).fetchall()
        return [row_to_dict(r) for r in rows]  # type: ignore[misc]

    def list_narrative_events(self) -> list[dict[str, Any]]:
        """Return narrative_events (EA-03), chronology then reveal order."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM narrative_events
                ORDER BY
                  CASE WHEN chronology_order IS NULL THEN 1 ELSE 0 END,
                  chronology_order ASC,
                  CASE WHEN reveal_order IS NULL THEN 1 ELSE 0 END,
                  reveal_order ASC,
                  rowid ASC
                """
            ).fetchall()
        return [row_to_dict(r) for r in rows]  # type: ignore[misc]

    # --- work orders / requests ---

    def create_work_order(
        self,
        principal: Principal,
        *,
        origin: str,
        narrative_need: str | None = None,
        entity_id: str | None = None,
        state_id: str | None = None,
        upstream_request_id: str | None = None,
    ) -> dict[str, Any]:
        principal.require("propose", "visual_dev")
        if origin not in ("visual_dev_plan", "upstream_request", "visual_dev_rework"):
            raise C23sError(f"bad origin {origin}")
        wid = _uid("wo")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO work_orders(
                  work_order_id, origin, status, entity_id, state_id,
                  upstream_request_id, narrative_need
                ) VALUES (?, ?, 'needs_placement', ?, ?, ?, ?)
                """,
                (wid, origin, entity_id, state_id, upstream_request_id, narrative_need),
            )
            row = conn.execute(
                "SELECT * FROM work_orders WHERE work_order_id=?", (wid,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def file_upstream_request(
        self,
        principal: Principal,
        *,
        narrative_need: str,
        bible_ref: str | None = None,
        coalesce_key: str | None = None,
    ) -> dict[str, Any]:
        """RQ-01 / RQ-07: Comic/Animation propose request → WorkOrder (coalesce duplicates)."""
        if not (
            principal.can("propose", "comic")
            or principal.can("propose", "animation")
            or principal.can("propose", "shared_knowledge")
        ):
            raise AuthzError(f"{principal.id} cannot file UpstreamRequest")
        key = coalesce_key or narrative_need.strip().lower()
        with self._conn() as conn:
            existing = conn.execute(
                """
                SELECT * FROM work_orders
                WHERE coalesce_key=? AND status NOT IN ('fulfilled','waived','rejected')
                LIMIT 1
                """,
                (key,),
            ).fetchone()
            rid = _uid("req")
            if existing:
                wid = existing["work_order_id"]
                conn.execute(
                    """
                    INSERT INTO upstream_requests(
                      request_id, principal_id, bible_ref, narrative_need,
                      status, work_order_id, coalesce_key
                    ) VALUES (?, ?, ?, ?, 'open', ?, ?)
                    """,
                    (rid, principal.id, bible_ref, narrative_need, wid, key),
                )
            else:
                wid = _uid("wo")
                conn.execute(
                    """
                    INSERT INTO work_orders(
                      work_order_id, origin, status, upstream_request_id,
                      narrative_need, coalesce_key
                    ) VALUES (?, 'upstream_request', 'needs_placement', ?, ?, ?)
                    """,
                    (wid, rid, narrative_need, key),
                )
                conn.execute(
                    """
                    INSERT INTO upstream_requests(
                      request_id, principal_id, bible_ref, narrative_need,
                      status, work_order_id, coalesce_key
                    ) VALUES (?, ?, ?, ?, 'open', ?, ?)
                    """,
                    (rid, principal.id, bible_ref, narrative_need, wid, key),
                )
            req = conn.execute(
                "SELECT * FROM upstream_requests WHERE request_id=?", (rid,)
            ).fetchone()
            wo = conn.execute(
                "SELECT * FROM work_orders WHERE work_order_id=?", (wid,)
            ).fetchone()
        return {"request": row_to_dict(req), "work_order": row_to_dict(wo)}

    def attach_cell_artifacts(
        self,
        principal: Principal,
        cell_id: str,
        *,
        artifact_ids: list[str],
        merge: bool = True,
    ) -> dict[str, Any]:
        """Link CAS artifacts onto a lock-matrix cell (bridge ingest hygiene)."""
        principal.require("propose", "shared_knowledge")
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM cells WHERE cell_id=?", (cell_id,)
            ).fetchone()
            if not row:
                raise C23sError(f"unknown cell {cell_id}")
            existing = json.loads(row["artifact_ids_json"] or "[]")
            if merge:
                merged = list(dict.fromkeys([*existing, *artifact_ids]))
            else:
                merged = list(artifact_ids)
            conn.execute(
                "UPDATE cells SET artifact_ids_json=? WHERE cell_id=?",
                (json.dumps(merged), cell_id),
            )
            row = conn.execute(
                "SELECT * FROM cells WHERE cell_id=?", (cell_id,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def promote_bridged_cell(
        self,
        principal: Principal,
        cell_id: str,
        *,
        lock_method: str | None = None,
        selection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """BR promote — Rafe closes cell + question + claims after filesystem APPROVED ingest.

        Filesystem APPROVED is the creative selection; this is not a multipass CG
        decide. Criteria freeze is skipped; selection records bridge provenance.
        """
        principal.require("approve", "shared_knowledge")
        if lock_method is not None:
            validate_geometry_lock_method(lock_method)
        with self._conn() as conn:
            cell = conn.execute(
                "SELECT * FROM cells WHERE cell_id=?", (cell_id,)
            ).fetchone()
            if not cell:
                raise C23sError(f"unknown cell {cell_id}")
            art_ids = json.loads(cell["artifact_ids_json"] or "[]")
            sel = selection or {
                "source": "bridge_approved_package",
                "artifact_ids": art_ids,
            }
            conn.execute(
                "UPDATE cells SET status='resolved' WHERE cell_id=?", (cell_id,)
            )
            qid = cell["question_id"]
            if qid:
                conn.execute(
                    """
                    UPDATE questions
                    SET status='resolved', selection_json=?
                    WHERE question_id=?
                    """,
                    (json.dumps(sel), qid),
                )
            for claim in conn.execute(
                """
                SELECT claim_id FROM claims
                WHERE entity_id=? AND status='proposed'
                """,
                (cell["entity_id"],),
            ).fetchall():
                conn.execute(
                    "UPDATE claims SET status='approved' WHERE claim_id=?",
                    (claim["claim_id"],),
                )
            cell = conn.execute(
                "SELECT * FROM cells WHERE cell_id=?", (cell_id,)
            ).fetchone()
            question = (
                conn.execute(
                    "SELECT * FROM questions WHERE question_id=?", (qid,)
                ).fetchone()
                if qid
                else None
            )
        return {
            "cell": row_to_dict(cell),
            "question": row_to_dict(question) if question else None,
            "selection": sel,
        }

    def approve_shared_cell(
        self,
        principal: Principal,
        cell_id: str,
        *,
        lock_method: str | None = None,
    ) -> None:
        """Only Visual Dev may approve shared cells (RQ-06).

        When ``lock_method`` is supplied (setting/topology locks), soft-ref and
        prompt-only methods are rejected (VD-10 / R-DIR-4).
        Prefer ``promote_bridged_cell`` after bridge ingest so the linked question
        and claims close in the same step.
        """
        principal.require("approve", "shared_knowledge")
        if lock_method is not None:
            validate_geometry_lock_method(lock_method)
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE cells SET status='resolved' WHERE cell_id=?", (cell_id,)
            )
            if cur.rowcount == 0:
                raise C23sError(f"unknown cell {cell_id}")

    # --- CAS / artifacts ---

    def put_blob(self, principal: Principal, data: bytes) -> str:
        principal.require("propose", "shared_knowledge")
        return cas.put_bytes(data)

    def register_artifact(
        self,
        principal: Principal,
        *,
        kind: str,
        blob_hash: str | None,
        jurisdiction: str,
        artifact_id: str | None = None,
        meta: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        bible_ref: str | None = None,
        depends_on: list[str] | None = None,
    ) -> dict[str, Any]:
        """Register artifact; KS-06 — same idempotency_key returns existing row."""
        principal.require(
            "propose",
            jurisdiction if jurisdiction != "shared_knowledge" else "shared_knowledge",
        )
        if blob_hash and not cas.exists(blob_hash):
            raise C23sError(f"CAS miss for artifact: {blob_hash}")
        # Auto-stamp run_id when a pipeline run context is active (R-PIPE run system).
        try:
            from ideation.vd_pipeline.run_provenance import with_run_meta

            meta = with_run_meta(meta)
        except Exception:
            # Provenance is optional at import time.
            meta = meta or {}
        with self._conn() as conn:
            if idempotency_key:
                existing = conn.execute(
                    "SELECT * FROM artifacts WHERE idempotency_key=?",
                    (idempotency_key,),
                ).fetchone()
                if existing:
                    return row_to_dict(existing)  # type: ignore[return-value]
            aid = artifact_id or _uid("art")
            conn.execute(
                """
                INSERT INTO artifacts(
                  artifact_id, kind, blob_hash, jurisdiction, meta_json,
                  idempotency_key, bible_ref, depends_on_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    aid,
                    kind,
                    blob_hash,
                    jurisdiction,
                    json.dumps(meta or {}),
                    idempotency_key,
                    bible_ref,
                    json.dumps(depends_on or []),
                ),
            )
            row = conn.execute(
                "SELECT * FROM artifacts WHERE artifact_id=?", (aid,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    # --- release / resolve ---

    def publish_release(
        self,
        principal: Principal,
        *,
        tag: str,
        jurisdiction: str,
        entries: list[dict[str, str]],
        bible_ref: str | None = None,
        lineage_id: str | None = None,
    ) -> dict[str, Any]:
        """VD-08 / KS-08 / KS-CP-11 / VW-03 — immutable release tag (≠ checkpoint)."""
        principal.require("publish", jurisdiction)
        # VW-03 / CG-22: bible publish blocked on open WOs or escalated conflicts
        if jurisdiction == "visual_dev":
            blockers = self.open_milestone_blockers()
            if blockers:
                raise C23sError(
                    f"bible publish blocked: {len(blockers)} open WorkOrder(s) (VW-03)"
                )
            if self.has_escalated_conflicts():
                raise C23sError(
                    "bible publish blocked: escalated conflict requires adjudication (CG-22)"
                )
            # XT-02 / EA-14 — foundational release needs coverage when partitions exist
            with self._conn() as conn:
                n_parts = conn.execute(
                    "SELECT COUNT(*) AS c FROM source_partitions"
                ).fetchone()["c"]
            if int(n_parts) > 0 and not self.xt_coverage_complete(
                required_aspects=list(XT_REQUIRED_ASPECTS)
            ):
                raise C23sError(
                    "bible publish blocked: XT coverage incomplete (XT-02)"
                )
        with self._conn() as conn:
            if conn.execute(
                "SELECT 1 FROM release_manifests WHERE tag=?", (tag,)
            ).fetchone():
                raise C23sError(f"tag already exists (immutable): {tag}")
            # Bookmarks must not collide with release tags
            if conn.execute(
                "SELECT 1 FROM checkpoint_bookmarks WHERE alias=?", (tag,)
            ).fetchone():
                raise C23sError(f"tag collides with checkpoint bookmark: {tag}")
            # CG-15: creative checkpoint ids are not release tags
            if conn.execute(
                "SELECT 1 FROM creative_checkpoints WHERE checkpoint_id=?", (tag,)
            ).fetchone():
                raise C23sError(
                    "cannot publish creative checkpoint id as release (CG-15)"
                )
            conn.execute(
                """
                INSERT INTO release_manifests(
                  tag, jurisdiction, bible_ref, entries_json, created_by, lineage_id
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    tag,
                    jurisdiction,
                    bible_ref,
                    json.dumps(entries),
                    principal.id,
                    lineage_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM release_manifests WHERE tag=?", (tag,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def get_release(self, tag: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            return row_to_dict(
                conn.execute(
                    "SELECT * FROM release_manifests WHERE tag=?", (tag,)
                ).fetchone()
            )

    def resolve_context(
        self,
        principal: Principal,
        *,
        bible_ref: str | None,
        narrative_point: str,
        scope: dict[str, Any] | None = None,
        jurisdiction: str = "comic",
    ) -> dict[str, Any]:
        """CM-CM-01/03, KS-05/09/10 — fail closed without pin for comic/animation."""
        principal.require("read", "shared_knowledge")
        if jurisdiction in ("comic", "animation") and not bible_ref:
            raise C23sError(
                "bible_ref required for comic/animation resolve_context (KS-10)"
            )
        if bible_ref and self.get_release(bible_ref) is None:
            raise C23sError(f"unknown bible_ref tag: {bible_ref}")
        with self._conn() as conn:
            if bible_ref and conn.execute(
                "SELECT 1 FROM invalidated_bible_refs WHERE tag=?", (bible_ref,)
            ).fetchone():
                raise C23sError(
                    f"stale bible_ref {bible_ref!r} after CG rewind (KS-CP-07)"
                )

        scope = scope or {}
        wanted = scope.get("cells") or []  # list of {entity_id, state_id}
        # KS-09: required_cells that must be present → typed gaps when empty/missing
        required = scope.get("required_cells") or wanted
        cells_out: list[dict[str, Any]] = []
        gaps: list[dict[str, str]] = []
        with self._conn() as conn:
            if wanted or required:
                seen: set[tuple[str, str]] = set()
                for w in wanted or required:
                    key = (w["entity_id"], w["state_id"])
                    if key in seen:
                        continue
                    seen.add(key)
                    row = conn.execute(
                        """
                        SELECT * FROM cells
                        WHERE entity_id=? AND state_id=? AND status='resolved'
                        """,
                        (w["entity_id"], w["state_id"]),
                    ).fetchone()
                    if row:
                        cells_out.append(row_to_dict(row))  # type: ignore[arg-type]
                    else:
                        gaps.append(
                            {
                                "entity_id": w["entity_id"],
                                "state_id": w["state_id"],
                                "reason": "missing_or_unresolved",
                            }
                        )
            else:
                # Unscoped: approved-only projection (KS-05 / CM-CM-05)
                for row in conn.execute(
                    "SELECT * FROM cells WHERE status='resolved'"
                ).fetchall():
                    cells_out.append(row_to_dict(row))  # type: ignore[arg-type]

        payload: dict[str, Any] = {
            "bible_ref": bible_ref,
            "narrative_point": narrative_point,
            "scope": scope,
            "cells": cells_out,
            "gaps": gaps,
            "disclosure_constraints": scope.get("disclosure_constraints") or [],
        }
        if scope.get("expand_character_bundles"):
            from ideation.vd_pipeline.character_ingest import character_bundle

            slugs = scope.get("character_slugs") or sorted(
                {c.get("entity_id") for c in cells_out if c.get("entity_id")}
            )
            payload["character_bundles"] = [
                character_bundle(self, str(s)) for s in slugs if s
            ]
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode()
        ).hexdigest()
        payload["context_hash"] = digest
        return payload

    def resolve_or_request(
        self,
        principal: Principal,
        *,
        bible_ref: str,
        narrative_point: str,
        scope: dict[str, Any],
        jurisdiction: str = "comic",
    ) -> dict[str, Any]:
        """RQ-02 / CM-CM-04 — gaps open UpstreamRequest automatically."""
        ctx = self.resolve_context(
            principal,
            bible_ref=bible_ref,
            narrative_point=narrative_point,
            scope=scope,
            jurisdiction=jurisdiction,
        )
        requests = []
        for gap in ctx["gaps"]:
            need = (
                f"Need cell {gap['entity_id']}/{gap['state_id']} "
                f"for {narrative_point} ({gap['reason']})"
            )
            out = self.file_upstream_request(
                principal, narrative_need=need, bible_ref=bible_ref
            )
            requests.append(out)
        ctx["upstream_requests"] = requests
        return ctx

    def ingest_setting_package(
        self,
        principal: Principal,
        *,
        slug: str,
        approved: bool,
        plate_paths: list[Path] | None = None,
    ) -> dict[str, Any]:
        """KS-07 — APPROVED setting → entity + CAS artifacts (+ optional claim)."""
        principal.require("propose", "shared_knowledge")
        if not approved:
            raise C23sError(f"setting {slug} not APPROVED — refuse ingest")
        ent = self.upsert_entity(
            principal,
            entity_id=slug,
            kind="setting",
            significance_tier="principal",
            display_name=slug,
        )
        st = self.add_state(
            principal,
            entity_id=slug,
            label="canonical-lock",
            rationale="ingest from APPROVED setting package",
        )
        placed = self.place_cell(
            principal, entity_id=slug, state_id=st["state_id"]
        )
        artifacts = []
        for path in plate_paths or []:
            data = Path(path).read_bytes()
            digest = self.put_blob(principal, data)
            art = self.register_artifact(
                principal,
                kind="Plate",
                blob_hash=digest,
                jurisdiction="shared_knowledge",
                meta={"path": str(path), "setting": slug},
                idempotency_key=f"setting:{slug}:{Path(path).name}",
            )
            artifacts.append(art)
        cell = placed["cell"]
        art_ids = [a["artifact_id"] for a in artifacts]
        if art_ids:
            cell = self.attach_cell_artifacts(
                principal, cell["cell_id"], artifact_ids=art_ids
            )
        claim = self.propose_claim(
            principal,
            body=f"Ingested APPROVED setting package {slug}",
            claim_class="approved_choice",
            entity_id=slug,
        )
        if principal.can("approve", "shared_knowledge"):
            claim = self.approve_claim(principal, claim["claim_id"])
        return {
            "entity": ent,
            "state": st,
            "cell": cell,
            "artifacts": artifacts,
            "claim": claim,
        }

    def ingest_character_package(
        self,
        principal: Principal,
        *,
        slug: str,
        approved: bool,
        lock_path: Path | None = None,
        meta: dict[str, Any] | None = None,
        kind: str | None = None,
    ) -> dict[str, Any]:
        """BR-04 — APPROVED character/prop/group lock → entity + CAS + cell."""
        principal.require("propose", "shared_knowledge")
        if not approved:
            raise C23sError(f"character {slug} not APPROVED — refuse ingest")
        if lock_path is None or not Path(lock_path).is_file():
            raise C23sError(f"missing lock image for {slug}")
        from ideation.vd_pipeline.character_ingest import entity_kind_for_slug

        ekind = kind or entity_kind_for_slug(slug)
        if ekind not in ("character", "prop", "group"):
            raise C23sError(f"invalid character package kind: {ekind}")
        ent = self.upsert_entity(
            principal,
            entity_id=slug,
            kind=ekind,
            significance_tier="principal" if ekind != "group" else "supporting",
            display_name=slug,
        )
        st = self.add_state(
            principal,
            entity_id=slug,
            label="concept-lock",
            rationale="ingest from APPROVED concept lock",
        )
        placed = self.place_cell(
            principal, entity_id=slug, state_id=st["state_id"]
        )
        data = Path(lock_path).read_bytes()
        digest = self.put_blob(principal, data)
        art = self.register_artifact(
            principal,
            kind="ConceptLock",
            blob_hash=digest,
            jurisdiction="shared_knowledge",
            meta={"slug": slug, "approved": meta or {}, "path": str(lock_path)},
            idempotency_key=f"character:{slug}:lock",
        )
        cell = self.attach_cell_artifacts(
            principal, placed["cell"]["cell_id"], artifact_ids=[art["artifact_id"]]
        )
        claim = self.propose_claim(
            principal,
            body=f"Ingested APPROVED character lock {slug}",
            claim_class="approved_choice",
            entity_id=slug,
        )
        if principal.can("approve", "shared_knowledge"):
            claim = self.approve_claim(principal, claim["claim_id"])
        return {
            "entity": ent,
            "state": st,
            "cell": cell,
            "artifact": art,
            "claim": claim,
        }

    def assemble_bible_pdf(
        self,
        principal: Principal,
        *,
        tag: str,
        renderer_version: str = "vb-pdf-1",
        include_sheets: bool = False,
        write_export: bool = False,
    ) -> dict[str, Any]:
        """VB-01/02 — PDF from ReleaseManifest + CAS only; derived artifact.

        ``vb-pdf-1`` = hash stub (tests / fast path). ``vb-pdf-2`` = real PDF
        with downsized BiblePreview images (see ideation.vd_pipeline.bible_pdf).
        """
        from ideation.vd_pipeline.bible_pdf import assemble_from_release

        return assemble_from_release(
            self,
            principal,
            tag=tag,
            renderer_version=renderer_version,
            include_sheets=include_sheets,
            write_export=write_export,
        )

    # --- convergence graph minimal ---

    def initiate_convergence_graph(self, principal: Principal) -> dict[str, Any]:
        """CG-01"""
        principal.require("propose", "visual_dev")
        cid = "checkpoint_0"
        graph = {"frontier": [], "conflicts": [], "questions": []}
        with self._conn() as conn:
            conn.execute("DELETE FROM creative_checkpoints")  # fresh graph for thin API
            conn.execute(
                """
                INSERT INTO creative_checkpoints(checkpoint_id, parent_id, graph_json, authoritative)
                VALUES (?, NULL, ?, 1)
                """,
                (cid, json.dumps(graph)),
            )
        return {"checkpoint_id": cid, "graph": graph, "conflict_queue": []}

    def seed_question(
        self, principal: Principal, *, prompt: str, cell_id: str | None = None
    ) -> dict[str, Any]:
        """CG-02"""
        principal.require("propose", "visual_dev")
        qid = _uid("q")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO questions(question_id, cell_id, status, payload_json)
                VALUES (?, ?, 'unresolved', ?)
                """,
                (qid, cell_id, json.dumps({"prompt": prompt})),
            )
            row = conn.execute(
                "SELECT * FROM questions WHERE question_id=?", (qid,)
            ).fetchone()
            # append to latest checkpoint frontier
            cp = conn.execute(
                """
                SELECT * FROM creative_checkpoints
                WHERE authoritative=1 ORDER BY rowid DESC LIMIT 1
                """
            ).fetchone()
            if cp:
                g = json.loads(cp["graph_json"])
                g.setdefault("frontier", []).append(qid)
                conn.execute(
                    "UPDATE creative_checkpoints SET graph_json=? WHERE checkpoint_id=?",
                    (json.dumps(g), cp["checkpoint_id"]),
                )
        return row_to_dict(row)  # type: ignore[return-value]

    def conflict_queue_empty(self) -> bool:
        with self._conn() as conn:
            n = conn.execute(
                "SELECT COUNT(*) AS c FROM conflicts WHERE status IN ('queued','open')"
            ).fetchone()["c"]
        return int(n) == 0

    def select_next_ordinary(self, principal: Principal) -> str | None:
        """CG-03: None if conflicts pending."""
        principal.require("read", "visual_dev")
        if not self.conflict_queue_empty():
            return None
        with self._conn() as conn:
            row = conn.execute(
                "SELECT question_id FROM questions WHERE status='unresolved' LIMIT 1"
            ).fetchone()
        return row["question_id"] if row else None

    def enqueue_conflict(
        self, principal: Principal, *, participants: list[str], payload: dict | None = None
    ) -> dict[str, Any]:
        principal.require("propose", "visual_dev")
        cid = _uid("cf")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO conflicts(conflict_id, status, participants_json, payload_json)
                VALUES (?, 'queued', ?, ?)
                """,
                (cid, json.dumps(participants), json.dumps(payload or {})),
            )
            row = conn.execute(
                "SELECT * FROM conflicts WHERE conflict_id=?", (cid,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def register_study(
        self,
        principal: Principal,
        *,
        entity_id: str,
        blob_hash: str,
        canon_status: str = "noncanonical",
    ) -> dict[str, Any]:
        """VD-03 — noncanonical character/environment study."""
        return self.register_artifact(
            principal,
            kind="Study",
            blob_hash=blob_hash,
            jurisdiction="shared_knowledge",
            meta={"entity_id": entity_id, "canon_status": canon_status},
        )

    def promote_study_to_canon(
        self, principal: Principal, artifact_id: str
    ) -> None:
        """VD-03 / R-DIR-3 — denied by default."""
        raise C23sError(
            f"cannot promote study {artifact_id} to master canon by default (VD-03)"
        )

    def commission_treatments(
        self,
        principal: Principal,
        question_id: str,
        *,
        treatment_artifact_ids: list[str],
    ) -> dict[str, Any]:
        """VD-04 — register divergent treatments on a question."""
        principal.require("propose", "visual_dev")
        if len(treatment_artifact_ids) < 2:
            raise C23sError("need ≥2 treatments (VD-04)")
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload_json FROM questions WHERE question_id=?",
                (question_id,),
            ).fetchone()
            if not row:
                raise C23sError(f"unknown question {question_id}")
            payload = json.loads(row["payload_json"] or "{}")
            payload["treatments"] = list(treatment_artifact_ids)
            payload["rejected_treatments"] = []
            conn.execute(
                "UPDATE questions SET payload_json=? WHERE question_id=?",
                (json.dumps(payload), question_id),
            )
        return self.get_question(question_id)  # type: ignore[return-value]

    def select_treatment(
        self,
        principal: Principal,
        question_id: str,
        *,
        selected_artifact_id: str,
    ) -> dict[str, Any]:
        """VD-04 — select one; retain rejects."""
        principal.require("approve", "visual_dev")
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload_json FROM questions WHERE question_id=?",
                (question_id,),
            ).fetchone()
            if not row:
                raise C23sError(f"unknown question {question_id}")
            payload = json.loads(row["payload_json"] or "{}")
            treatments = list(payload.get("treatments") or [])
            if selected_artifact_id not in treatments:
                raise C23sError("selected treatment not in commissioned set")
            payload["rejected_treatments"] = [
                t for t in treatments if t != selected_artifact_id
            ]
            payload["selected_treatment"] = selected_artifact_id
            conn.execute(
                """
                UPDATE questions
                SET payload_json=?, selection_json=?
                WHERE question_id=?
                """,
                (
                    json.dumps(payload),
                    json.dumps({"treatment": selected_artifact_id}),
                    question_id,
                ),
            )
        return self.get_question(question_id)  # type: ignore[return-value]

    def detect_topology_conflict(
        self,
        principal: Principal,
        *,
        plate_counts: dict[str, int],
        expected: int,
    ) -> dict[str, Any]:
        """VD-05 — inconsistent stone counts block approve."""
        principal.require("propose", "visual_dev")
        bad = {k: v for k, v in plate_counts.items() if v != expected}
        if not bad:
            return {"conflict": None}
        cf = self.enqueue_conflict(
            principal,
            participants=list(bad.keys()),
            payload={"kind": "topology", "counts": plate_counts, "expected": expected},
        )
        return {"conflict": cf}

    def approve_setting_lock(
        self,
        principal: Principal,
        cell_id: str,
        *,
        plate_counts: dict[str, int],
        expected: int,
        lock_method: str,
    ) -> None:
        """VD-05 — approve blocked when topology disagrees."""
        detected = self.detect_topology_conflict(
            principal, plate_counts=plate_counts, expected=expected
        )
        if detected["conflict"]:
            raise C23sError("topology conflict blocks setting lock approve (VD-05)")
        self.approve_shared_cell(principal, cell_id, lock_method=lock_method)

    def propose_palette_rule(
        self,
        principal: Principal,
        *,
        location_id: str,
        palette: dict[str, Any],
        exception_entity_id: str | None = None,
    ) -> dict[str, Any]:
        """VD-06 — scoped palette with optional entity exception."""
        principal.require("propose", "visual_dev")
        edge = None
        if exception_entity_id:
            edge = self.wire_story_edge(
                principal,
                from_kind="palette",
                from_id=location_id,
                to_kind="entity",
                to_id=exception_entity_id,
                relation="palette_exception",
            )
        return {
            "location_id": location_id,
            "palette": palette,
            "exception_entity_id": exception_entity_id,
            "exception_edge": edge,
        }

    def compose_cells_at_point(
        self,
        principal: Principal,
        *,
        cell_ids: list[str],
        precedence: list[str] | None = None,
    ) -> dict[str, Any]:
        """EA-06 — compose compatible cell set with precedence on conflict."""
        principal.require("read", "shared_knowledge")
        return {
            "cells": cell_ids,
            "precedence": precedence or cell_ids,
        }

    def reconcile_at_event(
        self,
        principal: Principal,
        *,
        event_id: str,
        assertions: list[dict[str, str]],
    ) -> dict[str, Any]:
        """EA-07 — cross-entity inconsistency → Conflict."""
        principal.require("propose", "visual_dev")
        # Simple: duplicate keys with different values → conflict
        seen: dict[str, str] = {}
        for a in assertions:
            key = a["key"]
            if key in seen and seen[key] != a["value"]:
                cf = self.enqueue_conflict(
                    principal,
                    participants=[event_id, key],
                    payload={"assertions": assertions},
                )
                return {"conflict": cf}
            seen[key] = a["value"]
        return {"conflict": None, "ok": True}

    def project_with_disclosure(
        self,
        principal: Principal,
        *,
        bible_ref: str,
        narrative_point: str,
        scope: dict[str, Any],
        jurisdiction: str = "comic",
    ) -> dict[str, Any]:
        """EA-09 — early projection omits spoiled presentation packages."""
        ctx = self.resolve_context(
            principal,
            bible_ref=bible_ref,
            narrative_point=narrative_point,
            scope=scope,
            jurisdiction=jurisdiction,
        )
        spoil = set(scope.get("must_not_spoil") or [])
        out_cells = []
        for cell in ctx["cells"]:
            packages = json.loads(cell.get("packages_json") or "{}")
            if spoil and "presentation" in packages:
                packages = {k: v for k, v in packages.items() if k != "presentation"}
                cell = {**cell, "packages_json": json.dumps(packages)}
            out_cells.append(cell)
        ctx = {**ctx, "cells": out_cells, "disclosure_constraints": list(spoil)}
        return ctx

    def stage_panel_design(
        self,
        principal: Principal,
        *,
        bible_ref: str,
        entity_id: str,
        state_id: str,
        narrative_point: str,
    ) -> dict[str, Any]:
        """CM-PA-04 — cite cell; missing → UpstreamRequest."""
        principal.require("propose", "comic")
        return self.resolve_or_request(
            principal,
            bible_ref=bible_ref,
            narrative_point=narrative_point,
            scope={"cells": [{"entity_id": entity_id, "state_id": state_id}]},
            jurisdiction="comic",
        )

    def assert_beat_cells(
        self,
        principal: Principal,
        *,
        expected: list[tuple[str, str]],
        actual: list[tuple[str, str]],
    ) -> None:
        """CM-RD-03 — wrong entity-state vs beat fails gate."""
        principal.require("propose", "comic")
        if sorted(expected) != sorted(actual):
            raise C23sError(
                f"beat cell mismatch: expected {expected} got {actual} (CM-RD-03)"
            )

    def invalidate_depends_on(
        self,
        principal: Principal,
        artifact_id: str,
        *,
        reason: str,
    ) -> None:
        """CM-PA-06 — honor depends_on when architecture revises."""
        self.mark_artifact_stale(principal, artifact_id, reason=reason)


def open_c23s(db_path: Path | None = None) -> C23s:
    store = C23sStore(db_path) if db_path else C23sStore.default()
    return C23s(store)


def open_universe(universe_id: str, db_path: Path | None = None) -> C23s:
    """Open the CMS for one universe (one repository per universe)."""
    return open_c23s(db_path or c23s_paths.universe_db(universe_id))
