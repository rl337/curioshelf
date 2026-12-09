"""Write a project's kinds, entities and cells as a ``curioshelf-import/1`` stream.

Output is deterministic (kinds, entities, then cells, each sorted by key; fixed
field order), so two exports of the same data are byte-identical and diffs are
meaningful.  Importing an export into an empty project and exporting again gives
the same bytes.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

from curioshelf.importfmt.records import SPEC, SPEC2
from curioshelf.project_kinds import ProjectKinds, read_project_kinds

_KNOWN_CELL = {"sha256", "measurement", "provenance", "changeset"}


def export_records(
    kinds: ProjectKinds, source: dict[str, Any] | None = None
) -> Iterator[dict[str, Any]]:
    header: dict[str, Any] = {"spec": SPEC2 if (kinds.locales or kinds.strings) else SPEC}
    if source:
        header["source"] = dict(source)
    header["status_ladder"] = list(kinds.status_ladder)
    yield header

    for kid in sorted(kinds.templates):
        t = kinds.templates[kid]
        states = [
            s.name if not s.media else {"name": s.name, "media": dict(s.media)}
            for s in t.required_states
        ]
        rec: dict[str, Any] = {
            "record": "kind",
            "id": t.id,
            "label": t.label,
            "states": states,
        }
        if t.metadata_keys:
            rec["metadata_keys"] = list(t.metadata_keys)
        yield rec

    for lid in sorted(kinds.locales):
        d = kinds.locales[lid]
        rec = {"record": "locale", "id": lid, "label": d.get("label") or lid}
        if d.get("fallback"):
            rec["fallback"] = d["fallback"]
        if d.get("source"):
            rec["source"] = True
        if d.get("dir", "ltr") != "ltr":
            rec["dir"] = d["dir"]
        if d.get("plurals"):
            rec["plurals"] = list(d["plurals"])
        if d.get("selectors"):
            rec["selectors"] = list(d["selectors"])
        if d.get("overlay"):
            rec["overlay"] = True
        yield rec

    for eid in sorted(kinds.entities):
        e = kinds.entities[eid]
        meta = dict(e.metadata)
        links = meta.pop("links", None)
        rec = {
            "record": "entity",
            "id": e.id,
            "kind": e.kind,
            "name": e.name,
            "status": e.status,
        }
        if links:
            rec["links"] = dict(sorted(links.items()))
        if meta:
            rec["metadata"] = _sorted(meta)
        yield rec

    for key, variant, loc in sorted(kinds.strings, key=lambda i: (i[2], i[0], i[1])):
        row = kinds.strings[(key, variant, loc)]
        rec = {"record": "string", "key": key}
        if variant:
            rec["variant"] = variant
        rec.update({"locale": loc, "text": row["text"], "state": row.get("state", "machine")})
        if row.get("source_hash"):
            rec["source_hash"] = row["source_hash"]
        if row.get("entity"):
            rec["entity"] = row["entity"]
        for k in sorted(set(row) - {"text", "state", "source_hash", "entity"}):
            rec[k] = row[k]
        yield rec

    for eid in sorted(kinds.entities):
        e = kinds.entities[eid]
        for state in sorted(e.states):
            cell = e.states[state]
            if not cell or "sha256" not in cell:
                continue
            rec = {
                "record": "cell",
                "entity": e.id,
                "state": state,
                "digest": f"sha256:{cell['sha256']}",
            }
            if cell.get("measurement"):
                rec["media"] = _sorted(cell["measurement"])
            if cell.get("provenance"):
                rec["provenance"] = _sorted(cell["provenance"])
            for k in sorted(set(cell) - _KNOWN_CELL):
                rec[k] = cell[k]
            yield rec


def dump_stream(kinds: ProjectKinds, source: dict[str, Any] | None = None) -> str:
    return yaml.safe_dump_all(
        export_records(kinds, source),
        explicit_start=True,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )


def export_project(project_root: Path, source: dict[str, Any] | None = None) -> str:
    return dump_stream(read_project_kinds(Path(project_root)), source)


def _sorted(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _sorted(value[k]) for k in sorted(value)}
    return value
