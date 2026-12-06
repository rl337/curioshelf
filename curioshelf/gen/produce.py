"""Produce dependency graph, stale listing, regenerate, pin (GA-25…27)."""

from __future__ import annotations

from typing import Any, Protocol

from curioshelf.project_kinds import ProjectKinds


class ProduceGraphService(Protocol):
    def record_produce(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str,
        recipe: str | None = None,
        seed: int | None = None,
        tool: str | None = None,
        version: str | None = None,
        inputs: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]: ...

    def mark_upstream_changed(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str | None = None,
    ) -> dict[str, Any]: ...

    def list_stale(self, kinds: ProjectKinds) -> dict[str, Any]: ...

    def regenerate_stale(
        self,
        kinds: ProjectKinds,
        *,
        kind: str | None = None,
        budget: int | None = None,
        force: bool = False,
        keep_seed: bool = False,
    ) -> dict[str, Any]: ...

    def pin(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str | None = None,
        pinned: bool = True,
    ) -> dict[str, Any]: ...


class DefaultProduceGraphService:
    def record_produce(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str,
        recipe: str | None = None,
        seed: int | None = None,
        tool: str | None = None,
        version: str | None = None,
        inputs: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        deps = []
        for inp in inputs or []:
            deps.append(
                {
                    "entity_id": inp.get("entity_id"),
                    "state": inp.get("state"),
                    "artifact_id": inp.get("artifact_id"),
                }
            )
        record = {
            "recipe": recipe or (ent.metadata or {}).get("recipe") or entity_id,
            "seed": seed,
            "tool": tool or "gen.comfy.submit",
            "version": version or "1",
            "depends_on": deps,
            "hand_edited": False,
        }
        slot = dict(ent.states.get(state) or {})
        slot["produce"] = record
        slot["depends_on"] = deps
        ent.states[state] = slot
        # Index reverse edges on inputs for stale fan-out.
        for dep in deps:
            up_id = dep.get("entity_id")
            if not up_id or up_id not in kinds.entities:
                continue
            up = kinds.entities[up_id]
            dependents = list((up.metadata or {}).get("dependents") or [])
            edge = {"entity_id": entity_id, "state": state}
            if edge not in dependents:
                dependents.append(edge)
            up.metadata["dependents"] = dependents
        return {
            "ok": True,
            "entity_id": entity_id,
            "state": state,
            "produce": record,
            "depends_on": deps,
        }

    def mark_upstream_changed(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str | None = None,
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        if state:
            slot = dict(ent.states.get(state) or {})
            slot["content_version"] = int(slot.get("content_version") or 0) + 1
            ent.states[state] = slot
        else:
            ent.metadata["content_version"] = (
                int(ent.metadata.get("content_version") or 0) + 1
            )
        marked = self._propagate_stale(kinds, entity_id, state)
        return {
            "ok": True,
            "changed": entity_id,
            "stale_marked": marked,
            "stale_count": len(marked),
        }

    def list_stale(self, kinds: ProjectKinds) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        for ent in kinds.entities.values():
            pinned = bool((ent.metadata or {}).get("pinned"))
            for state_name, slot in (ent.states or {}).items():
                if not isinstance(slot, dict):
                    continue
                if slot.get("stale") or (ent.metadata or {}).get("stale"):
                    rows.append(
                        {
                            "entity_id": ent.id,
                            "state": state_name,
                            "reason": slot.get("stale_reason")
                            or (ent.metadata or {}).get("stale_reason")
                            or "upstream changed",
                            "pinned": pinned or bool(slot.get("pinned")),
                        }
                    )
            if (ent.metadata or {}).get("stale") and not any(
                r["entity_id"] == ent.id for r in rows
            ):
                rows.append(
                    {
                        "entity_id": ent.id,
                        "state": None,
                        "reason": (ent.metadata or {}).get("stale_reason")
                        or "upstream changed",
                        "pinned": pinned,
                    }
                )
        return {"ok": True, "stale": rows, "count": len(rows)}

    def regenerate_stale(
        self,
        kinds: ProjectKinds,
        *,
        kind: str | None = None,
        budget: int | None = None,
        force: bool = False,
        keep_seed: bool = False,
    ) -> dict[str, Any]:
        listed = self.list_stale(kinds)
        order = self._topo_order(kinds, listed.get("stale") or [])
        rebuilt: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        for item in order:
            ent = kinds.entities.get(item["entity_id"])
            if ent is None:
                continue
            if kind and ent.kind != kind:
                continue
            pinned = bool((ent.metadata or {}).get("pinned") or item.get("pinned"))
            if pinned and not force:
                skipped.append({**item, "reason": "pinned"})
                continue
            if budget is not None and len(rebuilt) >= budget:
                skipped.append({**item, "reason": "budget"})
                continue
            state = item.get("state") or "still"
            slot = dict(ent.states.get(state) or {})
            produce = dict(slot.get("produce") or {})
            generative = "comfy" in str(produce.get("tool") or "gen.comfy")
            action = "rerun_deterministic"
            if generative and not keep_seed:
                action = "reenter_candidates"
                ent.metadata["needs_review"] = True
                ent.metadata["review_stage"] = "candidates"
            slot["stale"] = False
            slot.pop("stale_reason", None)
            slot["regenerated"] = True
            slot["regen_action"] = action
            ent.states[state] = slot
            ent.metadata["stale"] = False
            ent.metadata.pop("stale_reason", None)
            rebuilt.append(
                {
                    "entity_id": ent.id,
                    "state": state,
                    "action": action,
                    "kind": ent.kind,
                }
            )
        return {
            "ok": True,
            "rebuilt": rebuilt,
            "skipped": skipped,
            "skipped_count": len(skipped),
            "order": [r["entity_id"] for r in rebuilt],
            "count": len(rebuilt),
        }

    def pin(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str | None = None,
        pinned: bool = True,
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        ent.metadata["pinned"] = pinned
        if state:
            slot = dict(ent.states.get(state) or {})
            slot["pinned"] = pinned
            ent.states[state] = slot
        return {"ok": True, "entity_id": entity_id, "pinned": pinned, "state": state}

    def _propagate_stale(
        self,
        kinds: ProjectKinds,
        entity_id: str,
        state: str | None,
    ) -> list[dict[str, Any]]:
        marked: list[dict[str, Any]] = []
        queue: list[tuple[str, str | None]] = [(entity_id, state)]
        seen: set[tuple[str, str | None]] = set()
        while queue:
            cur_id, cur_state = queue.pop(0)
            key = (cur_id, cur_state)
            if key in seen:
                continue
            seen.add(key)
            ent = kinds.entities.get(cur_id)
            if ent is None:
                continue
            # Mark dependents, not the changed root itself (unless already stale).
            for dep in list((ent.metadata or {}).get("dependents") or []):
                dep_id = dep.get("entity_id")
                dep_state = dep.get("state")
                child = kinds.entities.get(dep_id)
                if child is None:
                    continue
                reason = (
                    f"upstream {cur_id}"
                    + (f".{cur_state}" if cur_state else "")
                    + " changed"
                )
                if dep_state:
                    slot = dict(child.states.get(dep_state) or {})
                    slot["stale"] = True
                    slot["stale_reason"] = reason
                    child.states[dep_state] = slot
                child.metadata["stale"] = True
                child.metadata["stale_reason"] = reason
                marked.append(
                    {
                        "entity_id": dep_id,
                        "state": dep_state,
                        "reason": reason,
                        "pinned": bool((child.metadata or {}).get("pinned")),
                    }
                )
                queue.append((dep_id, dep_state))
        # Also mark entities whose depends_on points at the changed cell.
        for ent in kinds.entities.values():
            for st_name, slot in (ent.states or {}).items():
                if not isinstance(slot, dict):
                    continue
                for dep in slot.get("depends_on") or []:
                    if dep.get("entity_id") != entity_id:
                        continue
                    if state and dep.get("state") and dep.get("state") != state:
                        continue
                    reason = f"upstream {entity_id} changed"
                    slot = dict(slot)
                    slot["stale"] = True
                    slot["stale_reason"] = reason
                    ent.states[st_name] = slot
                    ent.metadata["stale"] = True
                    ent.metadata["stale_reason"] = reason
                    row = {
                        "entity_id": ent.id,
                        "state": st_name,
                        "reason": reason,
                        "pinned": bool((ent.metadata or {}).get("pinned")),
                    }
                    if row not in marked:
                        marked.append(row)
        return marked

    @staticmethod
    def _topo_order(
        kinds: ProjectKinds, stale_rows: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        # Kahn-ish: entities with no stale deps first.
        remaining = {r["entity_id"]: r for r in stale_rows}
        ordered: list[dict[str, Any]] = []
        while remaining:
            progress = False
            for eid, row in list(remaining.items()):
                ent = kinds.entities.get(eid)
                deps = []
                if ent is not None:
                    state = row.get("state")
                    slot = (ent.states.get(state) if state else None) or {}
                    if isinstance(slot, dict):
                        deps = [
                            d.get("entity_id")
                            for d in (slot.get("depends_on") or [])
                            if d.get("entity_id") in remaining
                        ]
                if not deps:
                    ordered.append(row)
                    del remaining[eid]
                    progress = True
            if not progress:
                ordered.extend(remaining.values())
                break
        return ordered
