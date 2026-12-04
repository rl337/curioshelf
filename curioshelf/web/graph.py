"""Graph browse helpers: universes / entities / runs over an open CMS session.

Universe == CurioShelf project. Entity/record nodes and run heads are walked from
the FOLK c23s repository rather than the legacy AssetManager tables.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# VCS record types that map to checkout entity kinds (see c23s/vcs/checkout.py).
ENTITY_RECORD_TYPES = ("agent", "collective", "place", "thing", "look", "concept")


def cms_info(session) -> dict[str, Any]:
    """Summary of the open CMS session (or empty)."""
    app = session.app
    cms = getattr(app, "_cms_session", None)
    if cms is None:
        return {"open": False}
    return {
        "open": True,
        "universe": cms.universe,
        "run_id": getattr(app, "_cms_run_id", None),
        "repo_root": str(cms.repo_root),
        "principal": cms.principal,
        "db": str(cms.api.store.db_path) if cms.api and cms.api.store else None,
    }


def list_entity_nodes(
    session,
    *,
    rev: str = "main",
    kind: str | None = None,
    include_checkout: bool = True,
) -> dict[str, Any]:
    """List graph nodes: checkout entities (preferred) + VCS records at rev.

    Comic/VD run isolates populate ``entities``; universe DBs often only have
    narrative ``source:`` / ``media:`` records until checkout.
    """
    app = session.app
    cms = getattr(app, "_cms_session", None)
    if cms is None:
        return {"ok": False, "error": "CMS not open", "entities": []}

    checkout: list[dict[str, Any]] = []
    if include_checkout:
        try:
            rows = cms.api.list_entities(kind=kind)
        except Exception:  # noqa: BLE001
            rows = []
        for row in rows:
            checkout.append(
                {
                    "id": row.get("entity_id"),
                    "local_id": row.get("entity_id"),
                    "kind": row.get("kind"),
                    "name": row.get("display_name") or row.get("entity_id"),
                    "significance": row.get("significance_tier"),
                    "source": "checkout",
                    "aliases": _parse_json(row.get("aliases_json"), []),
                }
            )

    records_out: list[dict[str, Any]] = []
    vcs_error: str | None = None
    try:
        repo = cms.repository()
        if kind and kind in ENTITY_RECORD_TYPES:
            all_recs = repo.records(rev, rtype=kind)
        else:
            all_recs = repo.records(rev)
        for rid, body in all_recs.items():
            rtype = rid.split(":", 1)[0] if ":" in rid else "?"
            if kind and kind in ENTITY_RECORD_TYPES and rtype != kind:
                continue
            # when filtering checkout kinds (character/…), keep all VCS records unfiltered
            local = rid.split(":", 1)[1] if ":" in rid else rid
            records_out.append(
                {
                    "id": rid,
                    "local_id": local,
                    "kind": rtype,
                    "name": body.get("name") or body.get("display_name") or local,
                    "layer": body.get("layer"),
                    "significance": body.get("significance")
                    or body.get("significance_tier"),
                    "source": "vcs",
                    "rev": rev,
                }
            )
    except Exception as exc:  # noqa: BLE001 — run isolates may lack VCS tables
        vcs_error = str(exc)

    # Prefer checkout rows as the primary "entities" list when present (run graphs).
    primary = checkout if checkout else records_out
    if kind and checkout:
        primary = [e for e in checkout if e.get("kind") == kind]
    elif kind and not checkout:
        primary = [e for e in records_out if e.get("kind") == kind]

    primary.sort(key=lambda e: (e.get("kind") or "", e.get("name") or ""))
    records_out.sort(key=lambda e: (e.get("kind") or "", e.get("name") or ""))
    checkout.sort(key=lambda e: (e.get("kind") or "", e.get("name") or ""))
    out = {
        "ok": True,
        "rev": rev,
        "entities": primary,
        "records": records_out,
        "checkout": checkout,
        "counts": {
            "entities": len(primary),
            "vcs": len(records_out),
            "checkout": len(checkout),
            "by_kind": _count_by(primary, "kind"),
        },
        **cms_info(session),
    }
    if vcs_error:
        out["vcs_error"] = vcs_error
    return out


def _title_from_id(nid: str) -> str:
    return nid.replace("-", " ").replace("_", " ").strip().title()


def _humanize_partition(nid: str) -> dict[str, str]:
    """Turn ``source:scene-2`` style ids into readable label + context."""
    if ":" in nid:
        left, right = nid.split(":", 1)
        return {"label": _title_from_id(right), "context": left, "id": nid}
    return {"label": _title_from_id(nid), "context": "", "id": nid}


def _display_name(raw: str | None, nid: str) -> str:
    if raw and str(raw).strip() and str(raw).strip() != nid:
        return str(raw).strip()
    return _title_from_id(nid)


def _group_by_relation(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        buckets.setdefault(str(item["relation"]), []).append(item)
    out = []
    for rel, edges in sorted(buckets.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        edges.sort(
            key=lambda e: (
                e["neighbor"].get("type") or "",
                e["neighbor"].get("name") or "",
            )
        )
        out.append({"relation": rel, "count": len(edges), "edges": edges})
    return out


def get_entity_node(
    session,
    entity_id: str,
    *,
    rev: str = "main",
) -> dict[str, Any]:
    """Presentation payload for an entity: attributes + in/out edges (no raw dumps)."""
    app = session.app
    cms = getattr(app, "_cms_session", None)
    if cms is None:
        return {"ok": False, "error": "CMS not open"}

    rid = entity_id if ":" in entity_id else None
    local = entity_id.split(":", 1)[1] if ":" in entity_id else entity_id
    record_body: dict[str, Any] | None = None
    if rid:
        r = cms.run("show", rev=rev, record_id=rid)
        if r.ok and isinstance(r.data, dict):
            record_body = r.data.get("body") if isinstance(r.data.get("body"), dict) else r.data
    else:
        for rtype in ENTITY_RECORD_TYPES:
            candidate = f"{rtype}:{local}"
            r = cms.run("show", rev=rev, record_id=candidate)
            if r.ok and isinstance(r.data, dict):
                rid = candidate
                record_body = (
                    r.data.get("body") if isinstance(r.data.get("body"), dict) else r.data
                )
                break

    checkout = cms.api.get_entity(local)
    raw_states = cms.api.list_entity_states(local)
    try:
        edges = cms.api.list_story_edges(from_id=local) + [
            e
            for e in cms.api.list_story_edges(to_id=local)
            if e.get("from_id") != local
        ]
    except Exception:  # noqa: BLE001
        edges = []

    neighbor_cache: dict[str, dict[str, Any] | None] = {}

    def _neighbor(endpoint_kind: str, nid: str) -> dict[str, Any]:
        key = f"{endpoint_kind}:{nid}"
        if key not in neighbor_cache:
            row = cms.api.get_entity(nid) if endpoint_kind == "entity" else None
            neighbor_cache[key] = row
        row = neighbor_cache[key]
        if endpoint_kind == "entity" and row:
            return {
                "id": nid,
                "type": "entity",
                "kind": row.get("kind") or "entity",
                "name": _display_name(row.get("display_name"), nid),
                "walkable": True,
            }
        if endpoint_kind == "partition":
            human = _humanize_partition(nid)
            return {
                "id": nid,
                "type": "partition",
                "kind": "partition",
                "name": human["label"],
                "context": human["context"],
                "walkable": False,
            }
        return {
            "id": nid,
            "type": endpoint_kind or "unknown",
            "kind": endpoint_kind or "unknown",
            "name": nid,
            "walkable": False,
        }

    outgoing: list[dict[str, Any]] = []
    incoming: list[dict[str, Any]] = []
    for edge in edges:
        rel = str(edge.get("relation") or "unknown")
        if edge.get("from_id") == local:
            outgoing.append(
                {
                    "relation": rel,
                    "direction": "out",
                    "neighbor": _neighbor(
                        str(edge.get("to_kind") or "?"), str(edge.get("to_id") or "")
                    ),
                }
            )
        else:
            incoming.append(
                {
                    "relation": rel,
                    "direction": "in",
                    "neighbor": _neighbor(
                        str(edge.get("from_kind") or "?"), str(edge.get("from_id") or "")
                    ),
                }
            )

    name = None
    kind = None
    if checkout:
        name = _display_name(
            checkout.get("display_name") or checkout.get("entity_id"), local
        )
        kind = checkout.get("kind")
    if record_body:
        name = name or _display_name(
            record_body.get("name") or record_body.get("display_name"), local
        )
        kind = kind or (rid.split(":", 1)[0] if rid and ":" in rid else None)
    name = name or _title_from_id(local)

    aliases = _parse_json((checkout or {}).get("aliases_json"), [])
    if not isinstance(aliases, list):
        aliases = []

    attributes: list[dict[str, str]] = []
    attributes.append({"label": "Id", "value": local})
    if kind:
        attributes.append({"label": "Kind", "value": str(kind)})
    sig = (checkout or {}).get("significance_tier") or (checkout or {}).get("significance")
    if record_body and not sig:
        sig = record_body.get("significance") or record_body.get("significance_tier")
    if sig:
        attributes.append({"label": "Significance", "value": str(sig)})
    if aliases:
        attributes.append({"label": "Aliases", "value": ", ".join(str(a) for a in aliases)})
    # curated extra fields from VCS body (skip bulky / internal)
    skip = {
        "name",
        "display_name",
        "significance",
        "significance_tier",
        "layer",
        "aliases",
        "body",
    }
    if record_body:
        layer = record_body.get("layer")
        if layer:
            attributes.append({"label": "Layer", "value": str(layer)})
        for key, val in sorted(record_body.items()):
            if key in skip or val is None or val == "" or val == [] or val == {}:
                continue
            if isinstance(val, (dict, list)):
                continue
            attributes.append({"label": key.replace("_", " ").title(), "value": str(val)})

    states = [
        {
            "label": s.get("label") or s.get("state_id") or "?",
            "rationale": s.get("rationale") or "",
            "continuity": bool(s.get("continuity_significant")),
            "event_id": s.get("event_id"),
        }
        for s in raw_states
    ]

    out_groups = _group_by_relation(outgoing)
    in_groups = _group_by_relation(incoming)

    return {
        "ok": True,
        "id": local,
        "local_id": local,
        "name": name or local,
        "kind": kind,
        "rev": rev,
        "origin": "checkout" if checkout else "vcs",
        "attributes": attributes,
        "states": states,
        "outgoing": out_groups,
        "incoming": in_groups,
        "edge_totals": {
            "out": len(outgoing),
            "in": len(incoming),
            "total": len(outgoing) + len(incoming),
        },
        **cms_info(session),
    }


def list_refs(session, *, kind: str | None = None, all_status: bool = False) -> dict[str, Any]:
    app = session.app
    cms = getattr(app, "_cms_session", None)
    if cms is None:
        return {"ok": False, "error": "CMS not open", "refs": []}
    status = None if all_status else "active"
    refs = cms.repository().refs(kind=kind, status=status)
    return {"ok": True, "refs": refs, **cms_info(session)}


def list_work_areas(session) -> dict[str, Any]:
    app = session.app
    cms = getattr(app, "_cms_session", None)
    if cms is None:
        return {"ok": False, "error": "CMS not open", "work_areas": []}
    return {
        "ok": True,
        "work_areas": cms.repository().open_work_areas(),
        **cms_info(session),
    }


def list_runs(session, *, repo_root: Path | None = None) -> dict[str, Any]:
    """Filesystem + VCS run heads under the FOLK (or project) repo root."""
    app = session.app
    cms = getattr(app, "_cms_session", None)
    root = repo_root
    if root is None and cms is not None:
        root = Path(cms.repo_root)
    if root is None:
        root = app.current_project_path
    if root is None:
        return {"ok": False, "error": "repo_root required", "runs": []}

    root = Path(root)
    runs: list[dict[str, Any]] = []

    comic = root / "production" / "comic" / "runs"
    if comic.is_dir():
        for p in sorted(comic.iterdir()):
            if not p.is_dir():
                continue
            manifest = p / "RUN.json"
            meta: dict[str, Any] = {}
            if manifest.is_file():
                try:
                    meta = json.loads(manifest.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    meta = {}
            runs.append(
                {
                    "id": p.name,
                    "kind": "comic",
                    "path": str(p),
                    "status": meta.get("status"),
                    "run_kind": meta.get("kind"),
                    "legacy_run_id": meta.get("legacy_run_id"),
                    "has_c23s": (p / "c23s").is_dir() or (p / "c23s" / "c23s.sqlite").is_file(),
                    "meta": meta,
                }
            )

    folk = root / "production" / "folk-runs"
    if folk.is_dir():
        for p in sorted(folk.glob("*.sqlite")):
            if p.name.endswith("-shm") or p.name.endswith("-wal"):
                continue
            runs.append(
                {
                    "id": p.stem,
                    "kind": "folk-checkpoint",
                    "path": str(p),
                    "status": None,
                    "run_kind": "checkpoint",
                }
            )

    ingest: list[dict[str, Any]] = []
    if cms is not None:
        try:
            for ref in cms.repository().refs(kind="ingest_root"):
                ingest.append(
                    {
                        "id": ref.get("name"),
                        "kind": "ingest_root",
                        "commit_id": ref.get("commit_id"),
                        "status": (ref.get("meta") or {}).get("status"),
                        "created_at": ref.get("created_at"),
                        "meta": ref.get("meta") or {},
                    }
                )
        except Exception:  # noqa: BLE001
            pass

    return {
        "ok": True,
        "repo_root": str(root),
        "runs": runs,
        "ingest_roots": ingest,
        "counts": {
            "comic": sum(1 for r in runs if r["kind"] == "comic"),
            "folk_checkpoint": sum(1 for r in runs if r["kind"] == "folk-checkpoint"),
            "ingest_root": len(ingest),
        },
        **cms_info(session),
    }


def _count_by(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in rows:
        k = str(row.get(key) or "?")
        out[k] = out.get(k, 0) + 1
    return out


def _parse_json(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default
