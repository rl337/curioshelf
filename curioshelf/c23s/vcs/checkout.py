"""Project a ref's snapshot into the legacy mutable tables (design-cms-versioned-core §9).

The legacy tables (entities, entity_states, story_edges) are a *checkout*: rebuilt
wholesale from one ref, never merged, never a second source of truth.
"""

from __future__ import annotations

import json
from typing import Any

from curioshelf.c23s.vcs.canon import now_iso
from curioshelf.c23s.vcs.repository import Repository

_KIND = {
    "agent": "character",
    "collective": "group",
    "thing": "prop",
    "look": "biome",
    "concept": "system",
}
_ENTITY_TYPES = ("agent", "collective", "place", "thing", "look", "concept")


def checkout(repo: Repository, rev: str) -> dict[str, Any]:
    """Rebuild entities / entity_states / story_edges from ``rev``. Returns counts."""
    head = repo.resolve(rev)
    records = repo.records(head)
    part_of_parents = {
        b.get("to")
        for rid, b in records.items()
        if rid.startswith("relation:") and b.get("relation", "").split(".")[0] == "part_of"
    }
    # legacy ids are bare slugs; keep them unique across record types
    local: dict[str, str] = {}
    taken: set[str] = set()
    for rid in sorted(records):
        rtype, lid = rid.split(":", 1)
        if rtype not in _ENTITY_TYPES and rtype != "state":
            continue
        key = lid if lid not in taken else f"{rtype}-{lid}"
        taken.add(key)
        local[rid] = key

    def lid_of(rid: Any) -> str:
        return local.get(str(rid), str(rid).split(":", 1)[-1])

    n_ent = n_state = n_edge = 0
    with repo._tx() as conn:
        conn.execute("DELETE FROM story_edges")
        conn.execute("DELETE FROM entity_states")
        conn.execute("DELETE FROM entities")
        for rid, body in records.items():
            rtype = rid.split(":", 1)[0]
            if rtype not in _ENTITY_TYPES:
                continue
            kind = _KIND.get(rtype) or ("geography" if rid in part_of_parents else "setting")
            conn.execute(
                "INSERT INTO entities(entity_id, kind, significance_tier, display_name, aliases_json) VALUES (?, ?, ?, ?, ?)",
                (
                    lid_of(rid),
                    kind,
                    str(body.get("significance") or "supporting"),
                    str(body.get("name") or lid_of(rid)),
                    json.dumps(body.get("aliases") or []),
                ),
            )
            n_ent += 1
        for rid, body in records.items():
            if not rid.startswith("state:"):
                continue
            conn.execute(
                """INSERT INTO entity_states(state_id, entity_id, label, event_id, rationale,
                   continuity_significant, reveal_order) VALUES (?, ?, ?, ?, ?, 1, NULL)""",
                (
                    lid_of(rid),
                    lid_of(body.get("entity")),
                    str(body.get("label") or ""),
                    lid_of(body["from_event"]) if body.get("from_event") else None,
                    body.get("rationale"),
                ),
            )
            n_state += 1

        def edge(frm: str, to: str, relation: str, via: list[str]) -> None:
            nonlocal n_edge
            conn.execute(
                """INSERT OR IGNORE INTO story_edges(edge_id, from_kind, from_id, to_kind, to_id, relation,
                   via_partition_ids_json, meta_json) VALUES (?, 'entity', ?, 'entity', ?, ?, ?, ?)""",
                (
                    f"edge_{relation}_{frm}_{to}"[:200],
                    frm,
                    to,
                    relation,
                    json.dumps(via),
                    json.dumps({"checkout_of": head}),
                ),
            )
            n_edge += 1

        for rid, body in records.items():
            if not rid.startswith("relation:"):
                continue
            rel = str(body.get("relation") or "").split(".")[0]
            frm, to = lid_of(body.get("from")), lid_of(body.get("to"))
            via = [str(x) for x in body.get("anchors") or []]
            if rel == "part_of":  # child part_of parent → parent contains child
                edge(to, frm, "contains", via)
                edge(frm, to, "located_in", via)
            elif rel == "styled_by":  # place styled_by look → look contributes_to place
                edge(to, frm, "contributes_to", via)
                edge(frm, to, "inherits", via)
            else:
                edge(frm, to, rel, via)
        conn.execute(
            "INSERT OR REPLACE INTO vcs_meta(key, value) VALUES ('checked_out', ?)",
            (json.dumps({"rev": rev, "commit": head, "at": now_iso()}),),
        )
    return {"commit": head, "entities": n_ent, "states": n_state, "edges": n_edge}
