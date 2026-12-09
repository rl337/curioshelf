"""Apply a parsed ``curioshelf-import/1`` stream to a project (see IMPORT_FORMAT.md).

Phases run in a fixed order so a stream's record order does not matter:
deletes first (cells, entities, kinds), then puts (kinds, entities, cells); within
a phase, in stream order.  A delete and a put of the same key therefore replaces.  Everything is
applied to an in-memory copy and written only if the whole stream is valid
(or ``continue_on_error`` is set), like an all-or-nothing ``ldapadd``.
"""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from curioshelf.assets.cas import FilesystemCas
from curioshelf.l10n import catalogue as L
from curioshelf.importfmt.records import (
    Problem,
    Record,
    normalise_digest,
    parse_stream,
)
from curioshelf.project_kinds import (
    KindEntity,
    ProjectKinds,
    read_project_kinds,
    write_project_kinds,
)

_CELL_RESERVED = {
    "entity",
    "state",
    "role",
    "digest",
    "file",
    "sha256",
    "media",
    "provenance",
    "changeset",
}
_ENTITY_RESERVED = {"id", "kind", "name", "status", "metadata", "links"}
_STRING_RESERVED = {"key", "variant", "locale", "text", "state", "source_hash", "entity"}


@dataclass
class Report:
    ok: bool = True
    committed: bool = False
    dry_run: bool = False
    counts: dict[str, dict[str, int]] = field(default_factory=dict)
    errors: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    missing_digests: list[dict[str, str]] = field(default_factory=list)
    changeset: str | None = None
    changes: list[dict[str, str]] = field(
        default_factory=list
    )  # what moved, not what stayed the same

    def bump(self, rtype: str, what: str, key: str | None = None) -> None:
        if key is not None and what != "unchanged":
            self.changes.append({"record": rtype, "key": key, "change": what})
        row = self.counts.setdefault(
            rtype, {"created": 0, "updated": 0, "unchanged": 0, "deleted": 0}
        )
        row[what] += 1

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "committed": self.committed,
            "dry_run": self.dry_run,
            "counts": self.counts,
            "errors": [str(e) for e in self.errors],
            "warnings": [str(w) for w in self.warnings],
            "missing_digests": self.missing_digests,
            "changeset": self.changeset,
            "changes": self.changes,
        }


def import_stream(
    source: Any,
    *,
    project_root: Path,
    base_dir: Path | None = None,
    dry_run: bool = False,
    continue_on_error: bool = False,
    verify: bool = False,
    allow_files: bool = True,
    kinds: ProjectKinds | None = None,
    save: Callable[[ProjectKinds], None] | None = None,
    changeset: str | None = None,
    prune: bool = False,
) -> Report:
    """Import ``source`` (YAML text or file object) into the project at ``project_root``.

    ``base_dir`` is where ``file:`` paths resolve (default: the project root).
    ``verify`` re-hashes every blob that a ``digest:`` points at (slow, off by default).
    ``allow_files=False`` rejects ``file:`` references; a server must set it, otherwise
    a caller could make it ingest any file the server can read.

    A running server holds the project's kinds in memory.  Pass that object as ``kinds``
    (it is copied, never mutated) and a ``save`` callback that adopts and persists the
    result, so the import is not later overwritten by the server's own state.  Without
    them the project is read from, and written back to, ``project_root``.

    ``changeset`` is the id of the change set this import becomes; every cell it creates or changes is stamped with it
    (cells it leaves alone keep the stamp of the change set that last touched them).

    ``prune`` makes the stream the whole truth for the kinds it mentions: after the puts, entities of those kinds that
    the stream does not name are deleted, and so are cells of the surviving ones that it does not name.  Use it when
    a producer regroups or renames what it exports, so the old shapes do not linger beside the new.
    """
    project_root = Path(project_root)
    stream = parse_stream(source)
    report = Report(
        dry_run=dry_run,
        errors=list(stream.errors),
        warnings=list(stream.warnings),
        changeset=changeset,
    )
    if stream.errors and not stream.header:
        report.ok = False
        return report

    kinds = copy.deepcopy(
        kinds if kinds is not None else read_project_kinds(project_root)
    )
    ladder = stream.header.get("status_ladder")
    if ladder:
        kinds.status_ladder = tuple(ladder)
    cas = FilesystemCas(project_root / "media" / "cas")
    applier = _Applier(
        kinds,
        cas,
        Path(base_dir) if base_dir else project_root,
        report,
        verify,
        dry_run,
        allow_files,
        changeset,
    )

    phases = [("delete", t) for t in ("cell", "string", "entity", "kind", "locale")] + [
        ("put", t) for t in ("kind", "locale", "entity", "string", "cell")
    ]
    for op, rtype in phases:
        batch = [r for r in stream.records if r.type == rtype and r.op == op]
        if rtype == "string" and op == "put":
            # the source locale first, so a translation's source_hash is taken from the source text of this same stream
            src = L.source_locale(kinds)
            batch.sort(key=lambda r: (L.normalise_locale(r.data["locale"]) != src, r.index))
        for rec in batch:
            applier.apply(rec)
    if any(r.type in ("locale", "string") for r in stream.records):
        for message in L.registry_problems(kinds):
            report.errors.append(Problem(0, "locales", message))
    if prune:
        applier.prune(stream.records)

    report.ok = not report.errors
    if (report.ok or continue_on_error) and not dry_run:
        (save or (lambda k: write_project_kinds(project_root, k)))(kinds)
        report.committed = True
    return report


class _Applier:
    def __init__(
        self,
        kinds: ProjectKinds,
        cas: FilesystemCas,
        base: Path,
        report: Report,
        verify: bool,
        dry: bool,
        allow_files: bool,
        changeset: str | None = None,
    ):
        self.changeset = changeset
        self.kinds, self.cas, self.base = kinds, cas, base
        self.report, self.verify, self.dry, self.allow_files = (
            report,
            verify,
            dry,
            allow_files,
        )

    def prune(self, records: list[Record]) -> None:
        puts = [r for r in records if r.op == "put"]
        named = {r.data["id"]: r.data["kind"] for r in puts if r.type == "entity"}
        cells = {(r.data["entity"], r.data["state"]) for r in puts if r.type == "cell"}
        scope = set(named.values())
        for eid, ent in list(self.kinds.entities.items()):
            if ent.kind not in scope:
                continue
            if eid not in named:
                del self.kinds.entities[eid]
                self.report.bump("entity", "deleted", eid)
                continue
            for state in [s for s, v in ent.states.items() if v and (eid, s) not in cells]:
                ent.states.pop(state)
                self.report.bump("cell", "deleted", f"{eid}/{state}")
        named_strings = {
            (r.data["key"], r.data.get("variant", ""), L.normalise_locale(r.data["locale"]))
            for r in puts
            if r.type == "string"
        }
        scope_locales = {k[2] for k in named_strings}
        for ident in [k for k in self.kinds.strings if k[2] in scope_locales and k not in named_strings]:
            del self.kinds.strings[ident]
            self.report.bump("string", "deleted", _string_key(*ident))

    def fail(self, rec: Record, msg: str) -> None:
        self.report.errors.append(Problem(rec.index, rec.key, msg))

    def apply(self, rec: Record) -> None:
        getattr(self, f"_{rec.type}")(rec)

    # -- kinds ---------------------------------------------------------
    def _kind(self, rec: Record) -> None:
        kid = rec.data["id"]
        before = self.kinds.templates.get(kid)
        if rec.op == "delete":
            if before is None:
                return self.fail(rec, "cannot delete: no such kind")
            users = sorted(e.id for e in self.kinds.entities.values() if e.kind == kid)
            if users:
                return self.fail(rec, f"cannot delete: used by entities {users[:5]}")
            del self.kinds.templates[kid]
            return self.report.bump("kind", "deleted", kid)
        states = [
            s if isinstance(s, dict) else {"name": s}
            for s in rec.data.get("states", [])
        ]
        self.kinds.register_templates(
            {
                kid: {
                    "id": kid,
                    "label": rec.data.get("label") or kid,
                    "required_states": states,
                    "metadata_keys": rec.data.get("metadata_keys") or [],
                }
            }
        )
        self.report.bump(
            "kind",
            _change(before and before.to_dict(), self.kinds.templates[kid].to_dict()),
            kid,
        )

    # -- entities ------------------------------------------------------
    def _entity(self, rec: Record) -> None:
        eid = rec.data["id"]
        before = self.kinds.entities.get(eid)
        if rec.op == "delete":
            if before is None:
                return self.fail(rec, "cannot delete: no such entity")
            del self.kinds.entities[eid]
            return self.report.bump("entity", "deleted", eid)
        d = rec.data
        if d["kind"] not in self.kinds.templates:
            return self.fail(rec, f"unknown kind {d['kind']!r} (declare a kind record)")
        status = d.get("status") or self.kinds.status_ladder[0]
        if status not in self.kinds.status_ladder:
            return self.fail(
                rec, f"status {status!r} not in ladder {list(self.kinds.status_ladder)}"
            )
        meta = dict(d.get("metadata") or {})
        meta.update({k: v for k, v in d.items() if k not in _ENTITY_RESERVED})
        if d.get("links"):
            meta["links"] = dict(sorted(d["links"].items()))
        # a put replaces the entity record but keeps cells that earlier imports bound
        states = dict(before.states) if before else {}
        for slot in self.kinds.templates[d["kind"]].required_states:
            states.setdefault(slot.name, None)
        ent = KindEntity(
            id=eid,
            kind=d["kind"],
            name=d.get("name") or eid,
            status=status,
            metadata=meta,
            states=states,
        )
        self.kinds.entities[eid] = ent
        self.report.bump(
            "entity", _change(before and before.to_dict(), ent.to_dict()), eid
        )

    # -- locales and strings -------------------------------------------
    def _locale(self, rec: Record) -> None:
        d = rec.data
        lid = L.normalise_locale(d["id"])
        before = self.kinds.locales.get(lid)
        if rec.op == "delete":
            if before is None:
                return self.fail(rec, "cannot delete: no such locale")
            held = sum(1 for k in self.kinds.strings if k[2] == lid)
            users = sorted(i for i, v in self.kinds.locales.items() if v.get("fallback") == lid)
            if held or users:
                return self.fail(rec, f"cannot delete: {held} strings and fallbacks {users} still use it")
            del self.kinds.locales[lid]
            return self.report.bump("locale", "deleted", lid)
        body: dict[str, Any] = {
            "label": d.get("label") or lid,
            "dir": d.get("dir", "ltr"),
            "source": bool(d.get("source", False)),
            "overlay": bool(d.get("overlay", False)),
            "plurals": list(d.get("plurals") or []),
            "selectors": list(d.get("selectors") or []),
        }
        if d.get("fallback"):
            body["fallback"] = L.normalise_locale(d["fallback"])
        if lid != d["id"]:
            self.report.warnings.append(Problem(rec.index, rec.key, f"locale id normalised to {lid}"))
        self.kinds.locales[lid] = body
        self.report.bump("locale", _change(before, body), lid)

    def _string(self, rec: Record) -> None:
        d = rec.data
        key, variant = d["key"], d.get("variant", "")
        loc = L.normalise_locale(d["locale"])
        ident = (key, variant, loc)
        before = self.kinds.strings.get(ident)
        if rec.op == "delete":
            if before is None:
                return self.fail(rec, "cannot delete: no such string")
            del self.kinds.strings[ident]
            return self.report.bump("string", "deleted", _string_key(*ident))
        if loc not in self.kinds.locales:
            return self.fail(rec, f"unknown locale {loc!r} (declare a locale record)")
        if d.get("entity") and d["entity"] not in self.kinds.entities:
            return self.fail(rec, f"unknown entity {d['entity']!r}")
        src = L.source_locale(self.kinds)
        is_source = loc == src
        source_row = None if is_source else self.kinds.strings.get((key, variant, src))
        if source_row is None and not is_source:
            # a plural category the source language lacks (few, many) is compared with the source's closest form
            head = variant.rpartition(".")[0]
            for tail in ("other", "one"):
                source_row = self.kinds.strings.get((key, f"{head}.{tail}" if head else tail, src))
                if source_row:
                    break
            source_row = source_row or self.kinds.strings.get((key, "", src))
        if source_row is not None and not is_source:
            want, got = L.placeholders(source_row["text"]), L.placeholders(d["text"])
            if want != got:
                return self.fail(rec, f"placeholders {got} do not match the source's {want}")
        row: dict[str, Any] = {"text": d["text"], "state": d.get("state") or ("source" if is_source else "machine")}
        if not is_source:
            current = self.kinds.strings.get((key, variant, src))
            if d.get("source_hash"):
                row["source_hash"] = d["source_hash"]
            elif before and before["text"] == d["text"] and before.get("source_hash"):
                row["source_hash"] = before["source_hash"]  # same text as before: keep what it was made against
            elif current:
                row["source_hash"] = L.hash_text(current["text"])
        if d.get("entity"):
            row["entity"] = d["entity"]
        row.update({k: v for k, v in d.items() if k not in _STRING_RESERVED})
        self.kinds.strings[ident] = row
        self.report.bump("string", _change(before, row), _string_key(*ident))

    # -- cells ---------------------------------------------------------
    def _cell(self, rec: Record) -> None:
        d = rec.data
        ent = self.kinds.entities.get(d["entity"])
        if ent is None:
            return self.fail(rec, f"unknown entity {d['entity']!r}")
        state = d["state"]
        before = ent.states.get(state)
        if rec.op == "delete":
            if not before:
                return self.fail(rec, "cannot delete: no such cell")
            ent.states[state] = None
            return self.report.bump("cell", "deleted", f"{d['entity']}/{state}")
        digest = self._blob(rec)
        if digest is None:
            return
        cell: dict[str, Any] = {"sha256": digest}
        if d.get("media"):
            cell["measurement"] = d["media"]
        if d.get("provenance"):
            cell["provenance"] = d["provenance"]
        cell.update({k: v for k, v in d.items() if k not in _CELL_RESERVED})
        what = _change(_unstamped(before), cell)
        if what == "unchanged":
            cell = before  # keep the stamp of the change set that last touched it
        elif self.changeset:
            cell["changeset"] = self.changeset
        ent.states[state] = cell
        self.report.bump("cell", what, f"{d['entity']}/{state}")

    def _blob(self, rec: Record) -> str | None:
        d = rec.data
        claimed = normalise_digest(d["sha256"]) if "sha256" in d else None
        if "file" in d:
            if not self.allow_files:
                return self.fail(
                    rec,
                    "file: references are not accepted here; upload the blob and use digest:",
                )
            path = (self.base / d["file"]).resolve()
            if not path.is_file():
                return self.fail(rec, f"file not found: {path}")
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if claimed and claimed != digest:
                return self.fail(rec, f"sha256 mismatch for {d['file']}")
            if not self.dry:
                self.cas.root.mkdir(parents=True, exist_ok=True)
                self.cas.put(raw)
            return digest
        digest = normalise_digest(d["digest"])
        if not self.cas.has(digest):
            self.report.missing_digests.append(
                {"entity": d["entity"], "state": d["state"], "digest": digest}
            )
            return self.fail(
                rec, f"blob {digest} is not in the store ({self.cas.root})"
            )
        if self.verify:
            raw = self.cas.get(digest)
            if raw is None or hashlib.sha256(raw).hexdigest() != digest:
                return self.fail(rec, f"blob {digest} is corrupt")
        return digest


def _string_key(key: str, variant: str, locale: str) -> str:
    return f"{locale}:{L.join_key(key, variant)}"


def _change(before: Any, after: Any) -> str:
    if not before:
        return "created"
    return "unchanged" if before == after else "updated"


def _unstamped(cell: Any) -> Any:
    return {k: v for k, v in cell.items() if k != "changeset"} if cell else cell
