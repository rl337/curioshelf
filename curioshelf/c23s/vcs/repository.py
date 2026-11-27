"""Git-like universe repository (design-cms-versioned-core.md).

One SQLite database per universe. Records are content-addressed objects; a commit is a
delta vs its first parent; refs name heads. Every write goes through a work area (runs,
hand edits) or a staging area (merge / cherry-pick / revert), and lands as exactly one
validated commit.
"""

from __future__ import annotations

import contextlib
import difflib
import json
import re
import sqlite3
import uuid
from collections.abc import Iterable, Iterator
from datetime import timedelta
from typing import Any

from curioshelf.c23s import cas
from curioshelf.c23s.authz import Principal
from curioshelf.c23s.store import C23sStore
from curioshelf.c23s.vcs.canon import (
    MISSING,
    canonical_json,
    decode_opt,
    encode_opt,
    get_ptr,
    now_iso,
    object_hash,
    parse_iso,
    same,
    set_ptr,
)
from curioshelf.c23s.vcs.records import (
    record_type,
    split_record_id,
    validate_snapshot,
    with_defaults,
)

SCHEMA_VERSION = "1"
JURISDICTION = "shared_knowledge"
SNAPSHOT_CACHE_EVERY = 32

SCHEMA = """
CREATE TABLE IF NOT EXISTS vcs_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vcs_objects (
  hash TEXT PRIMARY KEY, record_type TEXT NOT NULL, body_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vcs_commits (
  commit_id TEXT PRIMARY KEY, seq INTEGER NOT NULL, parents_json TEXT NOT NULL,
  kind TEXT NOT NULL, author TEXT NOT NULL, author_kind TEXT NOT NULL,
  run_id TEXT, pipeline TEXT, message TEXT NOT NULL DEFAULT '', status TEXT NOT NULL,
  created_at TEXT NOT NULL, inputs_json TEXT NOT NULL DEFAULT '{}',
  meta_json TEXT NOT NULL DEFAULT '{}', dropped_at TEXT);
CREATE TABLE IF NOT EXISTS vcs_changes (
  commit_id TEXT NOT NULL, record_id TEXT NOT NULL, record_type TEXT NOT NULL,
  hash TEXT, PRIMARY KEY (commit_id, record_id));
CREATE INDEX IF NOT EXISTS vcs_changes_record ON vcs_changes(record_id, hash);
CREATE TABLE IF NOT EXISTS vcs_derivations (
  commit_id TEXT NOT NULL, record_id TEXT NOT NULL, source_id TEXT NOT NULL,
  source_hash TEXT, PRIMARY KEY (commit_id, record_id, source_id));
CREATE TABLE IF NOT EXISTS vcs_refs (
  name TEXT PRIMARY KEY, commit_id TEXT NOT NULL, kind TEXT NOT NULL,
  meta_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vcs_reflog (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT NOT NULL, old_commit TEXT,
  new_commit TEXT, op TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vcs_snapshots (
  commit_id TEXT NOT NULL, record_id TEXT NOT NULL, hash TEXT NOT NULL,
  PRIMARY KEY (commit_id, record_id));
CREATE TABLE IF NOT EXISTS vcs_snapshot_cached (commit_id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS vcs_staging (
  staging_id TEXT PRIMARY KEY, purpose TEXT NOT NULL, owner TEXT NOT NULL,
  target_ref TEXT, new_head TEXT, base_commit TEXT, status TEXT NOT NULL,
  created_at TEXT NOT NULL, meta_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS vcs_staged (
  staging_id TEXT NOT NULL, record_id TEXT NOT NULL, aspect TEXT NOT NULL,
  state TEXT NOT NULL, base_json TEXT, ours_json TEXT, theirs_json TEXT, result_json TEXT,
  source_commit TEXT, resolution TEXT, derived_from_json TEXT NOT NULL DEFAULT '[]',
  seq INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (staging_id, record_id, aspect));
CREATE TABLE IF NOT EXISTS vcs_artifacts (
  artifact_id TEXT PRIMARY KEY, kind TEXT NOT NULL, rendered_from TEXT NOT NULL,
  manifest_json TEXT NOT NULL, media_hash TEXT, created_at TEXT NOT NULL,
  meta_json TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS vcs_drops (
  drop_id TEXT PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL,
  dropped_json TEXT NOT NULL, rewritten_json TEXT NOT NULL, refs_json TEXT NOT NULL,
  undone_at TEXT);
"""


class VcsError(ValueError):
    pass


class ConflictError(VcsError):
    def __init__(self, message: str, conflicts: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.conflicts = conflicts


class RecordValidationError(VcsError):
    def __init__(self, errors: dict[str, list[str]]) -> None:
        lines = [f"{rid}: {e}" for rid, errs in errors.items() for e in errs]
        super().__init__("validation failed:\n  " + "\n  ".join(lines[:30]))
        self.errors = errors


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


# --- three-way merge -----------------------------------------------------------


def merge_record(
    rtype: str,
    base: Any,
    ours: Any,
    theirs: Any,
    *,
    only: str | None = None,
) -> list[dict[str, Any]]:
    """Three-way merge of one record. Returns staged rows.

    Each row: {aspect, base, ours, theirs, result, state} where state is "resolved" or
    "conflict" and aspect "" means the whole record. Rows are only produced where theirs
    changes something relative to base.
    """
    rows: list[dict[str, Any]] = []

    def row(aspect: str, b: Any, o: Any, t: Any) -> None:
        if same(t, b) or same(o, t):
            return
        state = "resolved" if same(o, b) else "conflict"
        rows.append(
            {
                "aspect": aspect,
                "base": b,
                "ours": o,
                "theirs": t,
                "result": t if state == "resolved" else MISSING,
                "state": state,
            }
        )

    if same(theirs, base):
        return rows
    if theirs is MISSING or ours is MISSING:
        if only is not None and theirs is MISSING and ours is not MISSING:
            # picking one aspect of a deletion removes just that aspect
            b_doc = base if isinstance(base, dict) else {}
            row(only, get_ptr(b_doc, only), get_ptr(ours, only), MISSING)
            return rows
        # add / delete / delete-vs-modify are whole-record decisions (an aspect pick of a
        # record we don't have brings the whole record: half a record can't validate)
        row("", base, ours, theirs)
        return rows
    rt = record_type(rtype)
    b_doc = base if isinstance(base, dict) else {}
    o_doc = ours if isinstance(ours, dict) else {}
    t_doc = theirs if isinstance(theirs, dict) else {}
    aspects = [only] if only is not None else rt.aspects_of(b_doc, o_doc, t_doc)
    for ptr in aspects:
        row(ptr, get_ptr(b_doc, ptr), get_ptr(o_doc, ptr), get_ptr(t_doc, ptr))
    return rows


def apply_rows(current: Any, rows: Iterable[dict[str, Any]]) -> Any:
    """Apply resolved rows (in order) to a record body (MISSING = absent)."""
    out = current
    for r in rows:
        if r["state"] != "resolved":
            continue
        if r["aspect"] == "":
            out = r["result"]
        else:
            out = set_ptr(out if isinstance(out, dict) else {}, r["aspect"], r["result"])
    return out


def _remap_ids(value: Any, id_map: dict[str, str]) -> Any:
    if isinstance(value, str):
        return id_map.get(value, value)
    if isinstance(value, list):
        return [_remap_ids(v, id_map) for v in value]
    if isinstance(value, dict):
        return {k: _remap_ids(v, id_map) for k, v in value.items()}
    return value


# --- repository ----------------------------------------------------------------


class Repository:
    """A universe repository over one c23s SQLite store."""

    def __init__(self, store: C23sStore) -> None:
        self.store = store

    # -- plumbing --

    @contextlib.contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        conn = self.store.connect()
        try:
            conn.executescript(SCHEMA)
            conn.execute(
                "INSERT OR IGNORE INTO vcs_meta(key, value) VALUES ('schema_version', ?)",
                (SCHEMA_VERSION,),
            )
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _require(principal: Principal, action: str = "propose") -> None:
        principal.require(action, JURISDICTION)

    def _put_object(self, conn: sqlite3.Connection, rtype: str, body: dict[str, Any]) -> str:
        h = object_hash(rtype, body)
        conn.execute(
            "INSERT OR IGNORE INTO vcs_objects(hash, record_type, body_json) VALUES (?, ?, ?)",
            (h, rtype, canonical_json(body)),
        )
        return h

    @staticmethod
    def _body(conn: sqlite3.Connection, h: str | None) -> Any:
        if h is None:
            return MISSING
        row = conn.execute("SELECT body_json FROM vcs_objects WHERE hash=?", (h,)).fetchone()
        if row is None:
            raise VcsError(f"missing object {h}")
        return json.loads(row[0])

    @staticmethod
    def _commit_row(conn: sqlite3.Connection, cid: str) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM vcs_commits WHERE commit_id=?", (cid,)).fetchone()
        if row is None:
            raise VcsError(f"unknown commit {cid!r}")
        d = dict(row)
        d["parents"] = json.loads(d.pop("parents_json"))
        d["inputs"] = json.loads(d.pop("inputs_json"))
        d["meta"] = json.loads(d.pop("meta_json"))
        return d

    def _resolve(self, conn: sqlite3.Connection, rev: str) -> str:
        row = conn.execute("SELECT commit_id FROM vcs_refs WHERE name=?", (rev,)).fetchone()
        if row is not None:
            return row[0]
        row = conn.execute("SELECT commit_id FROM vcs_commits WHERE commit_id=?", (rev,)).fetchone()
        if row is not None:
            return row[0]
        if len(rev) >= 6:
            rows = conn.execute(
                "SELECT commit_id FROM vcs_commits WHERE commit_id LIKE ?", (rev + "%",)
            ).fetchall()
            if len(rows) == 1:
                return rows[0][0]
        raise VcsError(f"unknown ref or commit {rev!r}")

    def _parents(self, conn: sqlite3.Connection, cid: str) -> list[str]:
        row = conn.execute(
            "SELECT parents_json FROM vcs_commits WHERE commit_id=?", (cid,)
        ).fetchone()
        if row is None:
            raise VcsError(f"unknown commit {cid!r}")
        return json.loads(row[0])

    def _first_parent_chain(self, conn: sqlite3.Connection, cid: str) -> list[str]:
        out = [cid]
        while True:
            ps = self._parents(conn, out[-1])
            if not ps:
                return out
            out.append(ps[0])

    def _ancestors(self, conn: sqlite3.Connection, cid: str) -> set[str]:
        seen: set[str] = set()
        stack = [cid]
        while stack:
            c = stack.pop()
            if c in seen:
                continue
            seen.add(c)
            stack.extend(self._parents(conn, c))
        return seen

    def _changes(self, conn: sqlite3.Connection, cid: str) -> dict[str, str | None]:
        return {
            r[0]: r[1]
            for r in conn.execute(
                "SELECT record_id, hash FROM vcs_changes WHERE commit_id=?", (cid,)
            ).fetchall()
        }

    def _snapshot(self, conn: sqlite3.Connection, cid: str | None) -> dict[str, str]:
        if cid is None:
            return {}
        chain: list[str] = []
        cur: str | None = cid
        snap: dict[str, str] = {}
        while cur is not None:
            if conn.execute(
                "SELECT 1 FROM vcs_snapshot_cached WHERE commit_id=?", (cur,)
            ).fetchone():
                snap = {
                    r[0]: r[1]
                    for r in conn.execute(
                        "SELECT record_id, hash FROM vcs_snapshots WHERE commit_id=?", (cur,)
                    ).fetchall()
                }
                break
            chain.append(cur)
            ps = self._parents(conn, cur)
            cur = ps[0] if ps else None
        for i, c in enumerate(reversed(chain)):
            for rid, h in self._changes(conn, c).items():
                if h is None:
                    snap.pop(rid, None)
                else:
                    snap[rid] = h
            if (i + 1) % SNAPSHOT_CACHE_EVERY == 0:
                self._cache_snapshot(conn, c, snap)
        if len(chain) > 1:
            self._cache_snapshot(conn, cid, snap)
        return dict(snap)

    @staticmethod
    def _cache_snapshot(conn: sqlite3.Connection, cid: str, snap: dict[str, str]) -> None:
        if conn.execute("SELECT 1 FROM vcs_snapshot_cached WHERE commit_id=?", (cid,)).fetchone():
            return
        conn.executemany(
            "INSERT OR IGNORE INTO vcs_snapshots(commit_id, record_id, hash) VALUES (?, ?, ?)",
            [(cid, rid, h) for rid, h in snap.items()],
        )
        conn.execute("INSERT OR IGNORE INTO vcs_snapshot_cached(commit_id) VALUES (?)", (cid,))

    def _bodies(self, conn: sqlite3.Connection, snap: dict[str, str]) -> dict[str, Any]:
        return {rid: self._body(conn, h) for rid, h in snap.items()}

    def _write_commit(
        self,
        conn: sqlite3.Connection,
        *,
        parents: list[str],
        kind: str,
        author: str,
        author_kind: str,
        changes: dict[str, str | None],
        message: str = "",
        status: str = "complete",
        run_id: str | None = None,
        pipeline: str | None = None,
        inputs: dict[str, Any] | None = None,
        meta: dict[str, Any] | None = None,
        derivations: dict[str, dict[str, str | None]] | None = None,
    ) -> str:
        if status not in ("complete", "partial"):
            raise VcsError(f"commit status must be complete|partial, got {status!r}")
        seq = (conn.execute("SELECT COALESCE(MAX(seq), 0) FROM vcs_commits").fetchone()[0]) + 1
        cid = (
            "c"
            + object_hash(
                "commit",
                {
                    "parents": parents,
                    "kind": kind,
                    "author": author,
                    "seq": seq,
                    "nonce": uuid.uuid4().hex,
                    "changes": sorted((k, v or "") for k, v in changes.items()),
                },
            )[:24]
        )
        conn.execute(
            """INSERT INTO vcs_commits(commit_id, seq, parents_json, kind, author, author_kind,
               run_id, pipeline, message, status, created_at, inputs_json, meta_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                cid,
                seq,
                json.dumps(parents),
                kind,
                author,
                author_kind,
                run_id,
                pipeline,
                message,
                status,
                now_iso(),
                canonical_json(inputs or {}),
                canonical_json(meta or {}),
            ),
        )
        for rid, h in changes.items():
            rtype, _ = split_record_id(rid)
            conn.execute(
                "INSERT INTO vcs_changes(commit_id, record_id, record_type, hash) VALUES (?, ?, ?, ?)",
                (cid, rid, rtype, h),
            )
        for rid, sources in (derivations or {}).items():
            for sid, sh in sources.items():
                conn.execute(
                    """INSERT OR REPLACE INTO vcs_derivations(commit_id, record_id, source_id, source_hash)
                       VALUES (?, ?, ?, ?)""",
                    (cid, rid, sid, sh),
                )
        return cid

    def _move_ref(
        self,
        conn: sqlite3.Connection,
        name: str,
        new_cid: str,
        *,
        op: str,
        actor: str,
        kind: str = "branch",
        meta: dict[str, Any] | None = None,
        expect_old: str | None = None,
    ) -> None:
        row = conn.execute("SELECT commit_id, kind FROM vcs_refs WHERE name=?", (name,)).fetchone()
        now = now_iso()
        if row is None:
            if not _SAFE_REF.match(name) or ".." in name or name.endswith("/"):
                raise VcsError(f"invalid ref name {name!r}")
            conn.execute(
                "INSERT INTO vcs_refs(name, commit_id, kind, meta_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (name, new_cid, kind, canonical_json(meta or {}), now, now),
            )
            old = None
        else:
            old = row[0]
            if expect_old is not None and old != expect_old:
                raise VcsError(f"ref {name!r} moved (expected {expect_old}, found {old})")
            if row[1] in ("tag", "ingest_root") and not op.startswith(("drop", "undrop", "force")):
                raise VcsError(f"{row[1]} {name!r} is immutable")
            conn.execute(
                "UPDATE vcs_refs SET commit_id=?, updated_at=? WHERE name=?", (new_cid, now, name)
            )
        conn.execute(
            "INSERT INTO vcs_reflog(ref, old_commit, new_commit, op, actor, at) VALUES (?, ?, ?, ?, ?, ?)",
            (name, old, new_cid, op, actor, now),
        )

    def _root_of(self, conn: sqlite3.Connection, cid: str) -> str:
        return self._first_parent_chain(conn, cid)[-1]

    def _validate(
        self,
        conn: sqlite3.Connection,
        snap: dict[str, str],
        changed: Iterable[str],
    ) -> None:
        bodies = self._bodies(conn, snap)
        changed_set = set(changed)
        # Report every problem in records this change touched, plus graph-level problems
        # and dangling references anywhere (a deletion can break an untouched record).
        errors: dict[str, list[str]] = {}
        for rid, errs in validate_snapshot(bodies).items():
            keep = [
                e
                for e in errs
                if rid in changed_set or rid == "__snapshot__" or "references missing record" in e
            ]
            if keep:
                errors[rid] = keep
        if errors:
            raise RecordValidationError(errors)

    # -- reading --

    def resolve(self, rev: str) -> str:
        with self._tx() as conn:
            return self._resolve(conn, rev)

    def commit_info(self, rev: str) -> dict[str, Any]:
        with self._tx() as conn:
            info = self._commit_row(conn, self._resolve(conn, rev))
            info["changes"] = self._changes(conn, info["commit_id"])
            return info

    def snapshot(self, rev: str) -> dict[str, str]:
        with self._tx() as conn:
            return self._snapshot(conn, self._resolve(conn, rev))

    def get(self, rev: str, record_id: str) -> Any:
        with self._tx() as conn:
            snap = self._snapshot(conn, self._resolve(conn, rev))
            return self._body(conn, snap.get(record_id))

    def records(
        self, rev: str, *, rtype: str | None = None, layer: str | None = None
    ) -> dict[str, dict[str, Any]]:
        with self._tx() as conn:
            snap = self._snapshot(conn, self._resolve(conn, rev))
            out = {}
            for rid, h in sorted(snap.items()):
                if rtype and not rid.startswith(rtype + ":"):
                    continue
                body = self._body(conn, h)
                if layer and body.get("layer") != layer:
                    continue
                out[rid] = body
            return out

    def log(self, rev: str, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._tx() as conn:
            out = []
            for cid in self._first_parent_chain(conn, self._resolve(conn, rev))[:limit]:
                info = self._commit_row(conn, cid)
                info["n_changes"] = conn.execute(
                    "SELECT COUNT(*) FROM vcs_changes WHERE commit_id=?", (cid,)
                ).fetchone()[0]
                out.append(info)
            return out

    def merge_base(self, a: str, b: str) -> str | None:
        with self._tx() as conn:
            return self._merge_base(conn, self._resolve(conn, a), self._resolve(conn, b))

    def _merge_base(self, conn: sqlite3.Connection, a: str, b: str) -> str | None:
        common = self._ancestors(conn, a) & self._ancestors(conn, b)
        if not common:
            return None
        qs = ",".join("?" * len(common))
        row = conn.execute(
            f"SELECT commit_id FROM vcs_commits WHERE commit_id IN ({qs}) ORDER BY seq DESC LIMIT 1",
            list(common),
        ).fetchone()
        return row[0]

    def diff(self, a: str, b: str) -> dict[str, Any]:
        """Records added/removed/changed from a to b, with changed aspects."""
        with self._tx() as conn:
            sa = self._snapshot(conn, self._resolve(conn, a))
            sb = self._snapshot(conn, self._resolve(conn, b))
            added = sorted(set(sb) - set(sa))
            removed = sorted(set(sa) - set(sb))
            changed = {}
            for rid in sorted(set(sa) & set(sb)):
                if sa[rid] == sb[rid]:
                    continue
                ba, bb = self._body(conn, sa[rid]), self._body(conn, sb[rid])
                rt = record_type(split_record_id(rid)[0])
                changed[rid] = [
                    p for p in rt.aspects_of(ba, bb) if not same(get_ptr(ba, p), get_ptr(bb, p))
                ]
            return {"added": added, "removed": removed, "changed": changed}

    # -- refs --

    def refs(self, *, kind: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        with self._tx() as conn:
            rows = conn.execute("SELECT * FROM vcs_refs ORDER BY name").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["meta"] = json.loads(d.pop("meta_json"))
                if kind and d["kind"] != kind:
                    continue
                if status and d["meta"].get("status", "active") != status:
                    continue
                out.append(d)
            return out

    def branch(
        self,
        principal: Principal,
        name: str,
        start: str,
        *,
        run_type: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> str:
        self._require(principal)
        with self._tx() as conn:
            if conn.execute("SELECT 1 FROM vcs_refs WHERE name=?", (name,)).fetchone():
                raise VcsError(f"ref {name!r} already exists")
            cid = self._resolve(conn, start)
            info = {
                "run_type": run_type,
                "parent_ref": start
                if conn.execute("SELECT 1 FROM vcs_refs WHERE name=?", (start,)).fetchone()
                else None,
                "ingest_root": self._root_of(conn, cid),
                "owner": principal.id,
                "status": "active",
                **(meta or {}),
            }
            self._move_ref(conn, name, cid, op="branch", actor=principal.id, meta=info)
            return cid

    def tag(
        self, principal: Principal, name: str, target: str, *, meta: dict[str, Any] | None = None
    ) -> str:
        self._require(principal)
        with self._tx() as conn:
            if conn.execute("SELECT 1 FROM vcs_refs WHERE name=?", (name,)).fetchone():
                raise VcsError(f"ref {name!r} already exists")
            cid = self._resolve(conn, target)
            self._move_ref(conn, name, cid, op="tag", actor=principal.id, kind="tag", meta=meta)
            return cid

    def reset(self, principal: Principal, name: str, target: str) -> str:
        self._require(principal, "promote")
        with self._tx() as conn:
            row = conn.execute("SELECT kind FROM vcs_refs WHERE name=?", (name,)).fetchone()
            if row is None or row[0] != "branch":
                raise VcsError(f"{name!r} is not a branch")
            cid = self._resolve(conn, target)
            self._move_ref(conn, name, cid, op="reset", actor=principal.id)
            return cid

    def set_ref_status(self, principal: Principal, name: str, status: str) -> None:
        if status not in ("active", "archived"):
            raise VcsError("status must be active|archived")
        self._require(principal)
        with self._tx() as conn:
            row = conn.execute("SELECT meta_json FROM vcs_refs WHERE name=?", (name,)).fetchone()
            if row is None:
                raise VcsError(f"unknown ref {name!r}")
            meta = json.loads(row[0])
            meta["status"] = status
            conn.execute(
                "UPDATE vcs_refs SET meta_json=? WHERE name=?", (canonical_json(meta), name)
            )

    def delete_ref(self, principal: Principal, name: str) -> None:
        self._require(principal, "promote")
        with self._tx() as conn:
            row = conn.execute("SELECT commit_id FROM vcs_refs WHERE name=?", (name,)).fetchone()
            if row is None:
                raise VcsError(f"unknown ref {name!r}")
            conn.execute("DELETE FROM vcs_refs WHERE name=?", (name,))
            conn.execute(
                "INSERT INTO vcs_reflog(ref, old_commit, new_commit, op, actor, at) VALUES (?, ?, NULL, 'delete', ?, ?)",
                (name, row[0], principal.id, now_iso()),
            )

    # -- ingest --

    def ingest_root(
        self,
        principal: Principal,
        *,
        records: dict[str, dict[str, Any]],
        ref_name: str,
        message: str = "",
        inputs: dict[str, Any] | None = None,
        also_ref: str | None = None,
    ) -> str:
        """Create a parentless ingest-root commit holding only source/media records."""
        self._require(principal)
        bad = [
            rid
            for rid in records
            if split_record_id(rid)[0] not in ("source", "media", "vocab_term")
        ]
        if bad:
            raise VcsError(f"ingest roots hold only source/media/vocab_term records: {bad[:5]}")
        with self._tx() as conn:
            if conn.execute("SELECT 1 FROM vcs_refs WHERE name=?", (ref_name,)).fetchone():
                raise VcsError(f"ref {ref_name!r} already exists")
            changes = {}
            for rid, body in records.items():
                full = with_defaults(rid, body)
                changes[rid] = self._put_object(conn, split_record_id(rid)[0], full)
            self._validate(conn, dict(changes), changes)  # type: ignore[arg-type]
            cid = self._write_commit(
                conn,
                parents=[],
                kind="ingest",
                author=principal.id,
                author_kind="system",
                changes=changes,  # type: ignore[arg-type]
                message=message,
                inputs=inputs,
            )
            self._move_ref(
                conn,
                ref_name,
                cid,
                op="ingest",
                actor=principal.id,
                kind="ingest_root",
                meta={"ingest_root": cid, "status": "active"},
            )
            if (
                also_ref
                and not conn.execute("SELECT 1 FROM vcs_refs WHERE name=?", (also_ref,)).fetchone()
            ):
                self._move_ref(
                    conn,
                    also_ref,
                    cid,
                    op="branch",
                    actor=principal.id,
                    meta={
                        "ingest_root": cid,
                        "parent_ref": ref_name,
                        "status": "active",
                        "owner": principal.id,
                    },
                )
            return cid

    # -- work areas (runs + hand edits) --

    def begin_work(
        self,
        principal: Principal,
        *,
        target_ref: str | None = None,
        base: str | None = None,
        new_head: str | None = None,
        run_id: str | None = None,
        pipeline: str | None = None,
        inputs: dict[str, Any] | None = None,
        author_kind: str = "run",
        run_type: str | None = None,
    ) -> WorkArea:
        """Branch rule: a pipeline given a branch modifies it (target_ref); otherwise it
        creates a new head (base + new_head)."""
        self._require(principal)
        if (target_ref is None) == (new_head is None):
            raise VcsError(
                "give exactly one of target_ref (modify a branch) or new_head (create a head)"
            )
        if new_head is not None and base is None:
            raise VcsError("a new head needs a base (an ingest root or commit)")
        if author_kind not in ("run", "human", "system"):
            raise VcsError("author_kind must be run|human|system")
        with self._tx() as conn:
            if target_ref is not None:
                row = conn.execute(
                    "SELECT commit_id, kind FROM vcs_refs WHERE name=?", (target_ref,)
                ).fetchone()
                if row is None:
                    raise VcsError(
                        f"unknown branch {target_ref!r} (pipelines never create branches implicitly)"
                    )
                if row[1] != "branch":
                    raise VcsError(f"{target_ref!r} is a {row[1]}, not a branch")
                base_cid = row[0]
            else:
                if conn.execute("SELECT 1 FROM vcs_refs WHERE name=?", (new_head,)).fetchone():
                    raise VcsError(f"ref {new_head!r} already exists")
                base_cid = self._resolve(conn, base)  # type: ignore[arg-type]
            sid = _uid("work")
            conn.execute(
                """INSERT INTO vcs_staging(staging_id, purpose, owner, target_ref, new_head, base_commit,
                   status, created_at, meta_json) VALUES (?, 'work', ?, ?, ?, ?, 'open', ?, ?)""",
                (
                    sid,
                    principal.id,
                    target_ref,
                    new_head,
                    base_cid,
                    now_iso(),
                    canonical_json(
                        {
                            "run_id": run_id,
                            "pipeline": pipeline,
                            "inputs": inputs or {},
                            "author_kind": author_kind,
                            "run_type": run_type,
                        }
                    ),
                ),
            )
        return WorkArea(self, principal, sid)

    def resume_work(self, principal: Principal, staging_id: str) -> WorkArea:
        with self._tx() as conn:
            row = conn.execute(
                "SELECT purpose, status FROM vcs_staging WHERE staging_id=?", (staging_id,)
            ).fetchone()
            if row is None or row[0] != "work":
                raise VcsError(f"unknown work area {staging_id!r}")
            if row[1] not in ("open", "conflict"):
                raise VcsError(f"work area {staging_id!r} is {row[1]}")
        return WorkArea(self, principal, staging_id)

    def open_work_areas(self) -> list[dict[str, Any]]:
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT * FROM vcs_staging WHERE status IN ('open','conflict') ORDER BY created_at"
            ).fetchall()
            return [dict(r) for r in rows]

    # -- promotion staging --

    def open_staging(self, principal: Principal, target_ref: str, *, message: str = "") -> Staging:
        self._require(principal)
        with self._tx() as conn:
            row = conn.execute(
                "SELECT commit_id, kind FROM vcs_refs WHERE name=?", (target_ref,)
            ).fetchone()
            if row is None or row[1] != "branch":
                raise VcsError(f"{target_ref!r} is not a branch")
            sid = _uid("stage")
            conn.execute(
                """INSERT INTO vcs_staging(staging_id, purpose, owner, target_ref, base_commit, status,
                   created_at, meta_json) VALUES (?, 'promotion', ?, ?, ?, 'open', ?, ?)""",
                (
                    sid,
                    principal.id,
                    target_ref,
                    row[0],
                    now_iso(),
                    canonical_json({"message": message, "extra_parents": []}),
                ),
            )
        return Staging(self, principal, sid)

    def resume_staging(self, principal: Principal, staging_id: str) -> Staging:
        with self._tx() as conn:
            row = conn.execute(
                "SELECT purpose, status FROM vcs_staging WHERE staging_id=?", (staging_id,)
            ).fetchone()
            if row is None or row[0] != "promotion":
                raise VcsError(f"unknown staging area {staging_id!r}")
        return Staging(self, principal, staging_id)

    # -- staleness + artifacts --

    def _last_writers(
        self, conn: sqlite3.Connection, head: str, snap: dict[str, str]
    ) -> dict[str, str]:
        """record_id → commit that wrote its current hash (first-parent walk)."""
        out: dict[str, str] = {}
        for cid in self._first_parent_chain(conn, head):
            for rid, h in self._changes(conn, cid).items():
                if rid not in out and h is not None and snap.get(rid) == h:
                    out[rid] = cid
            if len(out) == len(snap):
                break
        return out

    def derivations(self, rev: str, record_id: str) -> dict[str, str | None]:
        with self._tx() as conn:
            head = self._resolve(conn, rev)
            snap = self._snapshot(conn, head)
            writer = self._last_writers(conn, head, snap).get(record_id)
            if writer is None:
                return {}
            return {
                r[0]: r[1]
                for r in conn.execute(
                    "SELECT source_id, source_hash FROM vcs_derivations WHERE commit_id=? AND record_id=?",
                    (writer, record_id),
                ).fetchall()
            }

    def stale(self, rev: str) -> dict[str, Any]:
        """Records whose derivation sources changed or vanished; artifacts out of date."""
        with self._tx() as conn:
            head = self._resolve(conn, rev)
            snap = self._snapshot(conn, head)
            writers = self._last_writers(conn, head, snap)
            stale_records: dict[str, list[dict[str, Any]]] = {}
            for rid, cid in writers.items():
                for sid, sh in conn.execute(
                    "SELECT source_id, source_hash FROM vcs_derivations WHERE commit_id=? AND record_id=?",
                    (cid, rid),
                ).fetchall():
                    cur = snap.get(sid)
                    if cur != sh:
                        stale_records.setdefault(rid, []).append(
                            {
                                "source": sid,
                                "was": sh,
                                "now": cur,
                                "reason": "deleted" if cur is None else "changed",
                            }
                        )
                meta = json.loads(
                    conn.execute(
                        "SELECT meta_json FROM vcs_commits WHERE commit_id=?", (cid,)
                    ).fetchone()[0]
                )
                if meta.get("derived_from_dropped"):
                    stale_records.setdefault(rid, []).append({"reason": "derived_from_dropped"})
            stale_artifacts = []
            history = self._ancestors(conn, head)
            for r in conn.execute("SELECT * FROM vcs_artifacts").fetchall():
                manifest = json.loads(r["manifest_json"])
                # only artifacts rendered from this line of history
                if not manifest or r["rendered_from"] not in history:
                    continue
                changed = [rid for rid, h in manifest.items() if snap.get(rid) != h]
                if changed:
                    stale_artifacts.append(
                        {"artifact_id": r["artifact_id"], "kind": r["kind"], "changed": changed}
                    )
            return {"records": stale_records, "artifacts": stale_artifacts}

    def register_artifact(
        self,
        principal: Principal,
        *,
        kind: str,
        rendered_from: str,
        record_ids: Iterable[str],
        media_hash: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> str:
        """Artifacts are non-canonical renderings; they never enter snapshots."""
        self._require(principal)
        with self._tx() as conn:
            cid = self._resolve(conn, rendered_from)
            snap = self._snapshot(conn, cid)
            ids = list(record_ids)
            missing = [r for r in ids if r not in snap]
            if missing:
                raise VcsError(f"artifact references records absent at {cid}: {missing[:5]}")
            aid = _uid("art")
            conn.execute(
                """INSERT INTO vcs_artifacts(artifact_id, kind, rendered_from, manifest_json, media_hash,
                   created_at, meta_json) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    aid,
                    kind,
                    cid,
                    canonical_json({r: snap[r] for r in ids}),
                    media_hash,
                    now_iso(),
                    canonical_json(meta or {}),
                ),
            )
            return aid

    # -- media --

    @staticmethod
    def media_body(data: bytes, *, mime: str, **fields: Any) -> dict[str, Any]:
        """Store bytes in CAS; return a ``media`` record body referencing them."""
        digest = cas.put_bytes(data)
        return {"mime": mime, "blob_hash": digest, "bytes": len(data), **fields}

    # -- identity alignment --

    def align(
        self,
        ours: str,
        theirs: str,
        *,
        rtypes: Iterable[str] = (
            "agent",
            "collective",
            "place",
            "thing",
            "look",
            "concept",
            "event",
            "state",
        ),
        threshold: float = 0.6,
    ) -> dict[str, Any]:
        """Propose theirs→ours id map for heads that minted ids independently."""
        mine = {}
        other = {}
        for t in rtypes:
            mine.update(self.records(ours, rtype=t))
            other.update(self.records(theirs, rtype=t))
        mapping: dict[str, str] = {}
        review: list[dict[str, Any]] = []
        new: list[str] = []
        taken: set[str] = set()
        for tid, tb in sorted(other.items()):
            if tid in mine:
                mapping[tid] = tid
                taken.add(tid)
                continue
            ttype = tid.split(":", 1)[0]
            best, best_score = None, 0.0
            for mid, mb in mine.items():
                if mid.split(":", 1)[0] != ttype or mid in taken:
                    continue
                ta, ma = set(tb.get("anchors") or []), set(mb.get("anchors") or [])
                anchor = len(ta & ma) / len(ta | ma) if (ta or ma) else 0.0
                name = difflib.SequenceMatcher(
                    None, str(tb.get("name", tid)).lower(), str(mb.get("name", mid)).lower()
                ).ratio()
                score = 0.7 * anchor + 0.3 * name if (ta or ma) else name * 0.8
                if score > best_score:
                    best, best_score = mid, score
            if best is not None and best_score >= threshold:
                mapping[tid] = best
                taken.add(best)
            elif best is not None and best_score >= threshold / 2:
                review.append({"theirs": tid, "candidate": best, "score": round(best_score, 3)})
            else:
                new.append(tid)
        return {"map": mapping, "review": review, "new": new}

    # -- drop / undrop / gc --

    def _replay(
        self,
        conn: sqlite3.Connection,
        k: str,
        onto: str,
        *,
        actor: str,
        extra_meta: dict[str, Any],
        new_parents_tail: list[str],
    ) -> str:
        info = self._commit_row(conn, k)
        parent0 = info["parents"][0] if info["parents"] else None
        s_base = self._snapshot(conn, parent0)
        s_theirs = self._snapshot(conn, k)
        s_ours = self._snapshot(conn, onto)
        result = dict(s_ours)
        conflicts = []
        for rid in self._changes(conn, k):
            rtype = split_record_id(rid)[0]
            b = self._body(conn, s_base.get(rid))
            t = self._body(conn, s_theirs.get(rid))
            o = self._body(conn, s_ours.get(rid))
            rows = merge_record(rtype, b, o, t)
            bad = [r for r in rows if r["state"] == "conflict"]
            if bad:
                conflicts.extend({"commit": k, "record": rid, "aspect": r["aspect"]} for r in bad)
                continue
            body = apply_rows(o, rows)
            if body is MISSING:
                result.pop(rid, None)
            else:
                result[rid] = self._put_object(conn, rtype, body)
        if conflicts:
            raise ConflictError(f"cannot replay {k} without conflicts", conflicts)
        changes = {
            rid: result.get(rid)
            for rid in set(result) | set(s_ours)
            if result.get(rid) != s_ours.get(rid)
        }
        derivs: dict[str, dict[str, str | None]] = {}
        for rid, sid, sh in conn.execute(
            "SELECT record_id, source_id, source_hash FROM vcs_derivations WHERE commit_id=?", (k,)
        ).fetchall():
            derivs.setdefault(rid, {})[sid] = sh
        meta = dict(info["meta"])
        meta.update(extra_meta)
        meta["rewritten_from"] = k
        return self._write_commit(
            conn,
            parents=[onto, *new_parents_tail],
            kind=info["kind"],
            author=info["author"],
            author_kind=info["author_kind"],
            changes=changes,
            message=info["message"],
            status=info["status"],
            run_id=info["run_id"],
            pipeline=info["pipeline"],
            inputs=info["inputs"],
            meta=meta,
            derivations=derivs,
        )

    def drop_commit(
        self,
        principal: Principal,
        commit: str,
        *,
        mode: str = "abort",
        force_tags: bool = False,
    ) -> dict[str, Any]:
        """Delete a commit from existence: rewrite every branch containing it.

        mode: abort (refuse if later commits derive from it) | cascade (drop those too)
        | orphan (keep them, flagged derived_from_dropped).
        """
        self._require(principal, "promote")
        if mode not in ("abort", "cascade", "orphan"):
            raise VcsError("mode must be abort|cascade|orphan")
        with self._tx() as conn:
            target = self._resolve(conn, commit)
            tinfo = self._commit_row(conn, target)
            if tinfo["dropped_at"]:
                raise VcsError(f"{target} is already dropped")
            if not tinfo["parents"]:
                raise VcsError(
                    "ingest roots cannot be dropped; delete the refs that use them instead"
                )
            branches = conn.execute("SELECT name, commit_id, kind FROM vcs_refs").fetchall()
            chains: dict[str, list[str]] = {}
            for name, head, kind in branches:
                chain = self._first_parent_chain(conn, head)
                if target in chain:
                    if kind != "branch":
                        if not force_tags:
                            raise VcsError(
                                f"{kind} {name!r} contains {target}; pass force_tags=True to leave it in place"
                            )
                        continue
                    chains[name] = list(reversed(chain))  # root → head
                elif target in self._ancestors(conn, head):
                    raise VcsError(
                        f"{target} is reachable from {name!r} only through a merge's second parent; "
                        "drop is limited to first-parent history in v1"
                    )
            # dependents: later commits deriving from hashes this commit introduced
            introduced = {(rid, h) for rid, h in self._changes(conn, target).items() if h}
            drop_set = {target}
            dependents: set[str] = set()
            frontier = set(introduced)
            later: list[str] = []
            for chain in chains.values():
                idx = chain.index(target)
                later.extend(c for c in chain[idx + 1 :] if c not in later)
            later.sort(key=lambda c: self._commit_row(conn, c)["seq"])
            for c in later:
                rows = conn.execute(
                    "SELECT source_id, source_hash FROM vcs_derivations WHERE commit_id=?", (c,)
                ).fetchall()
                if any((sid, sh) in frontier for sid, sh in rows):
                    dependents.add(c)
                    if mode == "cascade":
                        drop_set.add(c)
                        frontier |= {(rid, h) for rid, h in self._changes(conn, c).items() if h}
            if dependents and mode == "abort":
                raise VcsError(
                    f"{len(dependents)} later commit(s) derive from {target}: "
                    f"{sorted(dependents)[:10]} (use mode='cascade' or 'orphan')"
                )
            # rewrite each branch: replay commits after the first dropped one
            mapping: dict[str, str] = {}
            ref_moves: dict[str, tuple[str, str]] = {}
            for name, chain in chains.items():
                idx = chain.index(target)
                new_tip = chain[idx - 1]
                for c in chain[idx:]:
                    if c in drop_set:
                        continue
                    if c in mapping:
                        new_tip = mapping[c]
                        continue
                    cinfo = self._commit_row(conn, c)
                    extra = {"derived_from_dropped": True} if c in dependents else {}
                    new_tip = self._replay(
                        conn,
                        c,
                        new_tip,
                        actor=principal.id,
                        extra_meta=extra,
                        new_parents_tail=cinfo["parents"][1:],
                    )
                    mapping[c] = new_tip
                ref_moves[name] = (chain[-1], new_tip)
            drop_id = _uid("drop")
            now = now_iso()
            for c in drop_set | set(mapping):
                conn.execute("UPDATE vcs_commits SET dropped_at=? WHERE commit_id=?", (now, c))
            for name, (old, new) in ref_moves.items():
                self._move_ref(
                    conn, name, new, op=f"drop:{drop_id}", actor=principal.id, expect_old=old
                )
            conn.execute(
                """INSERT INTO vcs_drops(drop_id, at, actor, dropped_json, rewritten_json, refs_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    drop_id,
                    now,
                    principal.id,
                    json.dumps(sorted(drop_set)),
                    json.dumps(mapping),
                    json.dumps({n: list(v) for n, v in ref_moves.items()}),
                ),
            )
            return {
                "drop_id": drop_id,
                "dropped": sorted(drop_set),
                "orphaned": sorted(dependents - drop_set),
                "rewritten": mapping,
                "refs": {n: {"old": o, "new": nw} for n, (o, nw) in ref_moves.items()},
            }

    def undrop(self, principal: Principal, drop_id: str) -> dict[str, Any]:
        """Restore ref positions from before a drop (only before GC removes the commits)."""
        self._require(principal, "promote")
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM vcs_drops WHERE drop_id=?", (drop_id,)).fetchone()
            if row is None:
                raise VcsError(f"unknown drop {drop_id!r}")
            if row["undone_at"]:
                raise VcsError(f"drop {drop_id} already undone")
            refs = json.loads(row["refs_json"])
            dropped = json.loads(row["dropped_json"])
            rewritten = json.loads(row["rewritten_json"])
            for c in dropped + list(rewritten):
                if (
                    conn.execute("SELECT 1 FROM vcs_commits WHERE commit_id=?", (c,)).fetchone()
                    is None
                ):
                    raise VcsError(
                        f"drop {drop_id} can no longer be undone: {c} was garbage-collected"
                    )
            now = now_iso()
            for name, (old, new) in refs.items():
                cur = conn.execute(
                    "SELECT commit_id FROM vcs_refs WHERE name=?", (name,)
                ).fetchone()
                if cur is None or cur[0] != new:
                    raise VcsError(f"ref {name!r} moved since the drop; reset it manually")
                self._move_ref(conn, name, old, op=f"undrop:{drop_id}", actor=principal.id)
            for c in dropped + list(rewritten):
                conn.execute("UPDATE vcs_commits SET dropped_at=NULL WHERE commit_id=?", (c,))
            for c in rewritten.values():
                conn.execute("UPDATE vcs_commits SET dropped_at=? WHERE commit_id=?", (now, c))
            conn.execute("UPDATE vcs_drops SET undone_at=? WHERE drop_id=?", (now, drop_id))
            return {"restored": {n: old for n, (old, _new) in refs.items()}}

    def gc(
        self,
        principal: Principal,
        *,
        grace_days: float = 7.0,
        purge_media: bool = False,
        now: str | None = None,
    ) -> dict[str, Any]:
        """Delete dropped commits past the grace period that nothing reaches; then
        unreferenced objects (and, with purge_media, their CAS files)."""
        self._require(principal, "promote")
        with self._tx() as conn:
            now_dt = parse_iso(now) if now else parse_iso(now_iso())
            cutoff = (now_dt - timedelta(days=grace_days)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            roots: set[str] = {
                r[0] for r in conn.execute("SELECT commit_id FROM vcs_refs").fetchall()
            }
            for old, new in conn.execute(
                "SELECT old_commit, new_commit FROM vcs_reflog WHERE at >= ?", (cutoff,)
            ).fetchall():
                roots |= {c for c in (old, new) if c}
            roots |= {
                r[0]
                for r in conn.execute(
                    "SELECT base_commit FROM vcs_staging WHERE status IN ('open','conflict') AND base_commit IS NOT NULL"
                ).fetchall()
            }
            roots |= {
                r[0] for r in conn.execute("SELECT rendered_from FROM vcs_artifacts").fetchall()
            }
            reachable: set[str] = set()
            for r in roots:
                if conn.execute("SELECT 1 FROM vcs_commits WHERE commit_id=?", (r,)).fetchone():
                    reachable |= self._ancestors(conn, r)
            victims = [
                r[0]
                for r in conn.execute(
                    "SELECT commit_id FROM vcs_commits WHERE dropped_at IS NOT NULL AND dropped_at < ?",
                    (cutoff,),
                ).fetchall()
                if r[0] not in reachable
            ]
            for c in victims:
                for table in (
                    "vcs_changes",
                    "vcs_derivations",
                    "vcs_snapshots",
                    "vcs_snapshot_cached",
                ):
                    conn.execute(f"DELETE FROM {table} WHERE commit_id=?", (c,))
                conn.execute("DELETE FROM vcs_commits WHERE commit_id=?", (c,))
            live: set[str] = {
                r[0]
                for r in conn.execute(
                    "SELECT hash FROM vcs_changes WHERE hash IS NOT NULL"
                ).fetchall()
            }
            live |= {r[0] for r in conn.execute("SELECT hash FROM vcs_snapshots").fetchall()}
            for (manifest,) in conn.execute("SELECT manifest_json FROM vcs_artifacts").fetchall():
                live |= set(json.loads(manifest).values())
            dead = [
                (h, t, b)
                for h, t, b in conn.execute(
                    "SELECT hash, record_type, body_json FROM vcs_objects"
                ).fetchall()
                if h not in live
            ]
            purged_files: list[str] = []
            if purge_media:
                live_blobs = {
                    json.loads(b).get("blob_hash")
                    for h, t, b in conn.execute(
                        "SELECT hash, record_type, body_json FROM vcs_objects WHERE record_type='media'"
                    ).fetchall()
                    if h in live
                }
                live_blobs |= {
                    r[0] for r in conn.execute("SELECT media_hash FROM vcs_artifacts").fetchall()
                }
                for _h, t, b in dead:
                    if t != "media":
                        continue
                    blob = json.loads(b).get("blob_hash")
                    if blob and blob not in live_blobs and cas.exists(blob):
                        cas.cas_path(blob).unlink()
                        purged_files.append(blob)
            for h, _t, _b in dead:
                conn.execute("DELETE FROM vcs_objects WHERE hash=?", (h,))
            return {
                "commits_deleted": sorted(victims),
                "objects_deleted": len(dead),
                "media_purged": purged_files,
            }


# --- work area -------------------------------------------------------------------


class WorkArea:
    """Run-private accumulation of changes; commits exactly once (design §4)."""

    def __init__(self, repo: Repository, principal: Principal, staging_id: str) -> None:
        self.repo = repo
        self.principal = principal
        self.staging_id = staging_id

    def _row(self, conn: sqlite3.Connection) -> dict[str, Any]:
        r = conn.execute(
            "SELECT * FROM vcs_staging WHERE staging_id=?", (self.staging_id,)
        ).fetchone()
        d = dict(r)
        d["meta"] = json.loads(d.pop("meta_json"))
        return d

    def _staged(self, conn: sqlite3.Connection) -> dict[str, tuple[Any, list[str]]]:
        return {
            r[0]: (decode_opt(r[1]), json.loads(r[2]))
            for r in conn.execute(
                "SELECT record_id, result_json, derived_from_json FROM vcs_staged WHERE staging_id=? ORDER BY seq",
                (self.staging_id,),
            ).fetchall()
        }

    @property
    def base_commit(self) -> str:
        with self.repo._tx() as conn:
            return self._row(conn)["base_commit"]

    def get(self, record_id: str) -> Any:
        with self.repo._tx() as conn:
            staged = self._staged(conn)
            if record_id in staged:
                return staged[record_id][0]
            snap = self.repo._snapshot(conn, self._row(conn)["base_commit"])
            return self.repo._body(conn, snap.get(record_id))

    def records(self, rtype: str | None = None) -> dict[str, Any]:
        """The work area's view: base snapshot + staged changes."""
        with self.repo._tx() as conn:
            snap = self.repo._snapshot(conn, self._row(conn)["base_commit"])
            out = {rid: self.repo._body(conn, h) for rid, h in snap.items()}
            for rid, (body, _d) in self._staged(conn).items():
                if body is MISSING:
                    out.pop(rid, None)
                else:
                    out[rid] = body
            return {k: v for k, v in sorted(out.items()) if not rtype or k.startswith(rtype + ":")}

    def _write(self, record_id: str, body: Any, derived_from: Iterable[str] | None) -> None:
        split_record_id(record_id)
        with self.repo._tx() as conn:
            row = self._row(conn)
            if row["status"] != "open":
                raise VcsError(f"work area is {row['status']}")
            prev = conn.execute(
                "SELECT derived_from_json FROM vcs_staged WHERE staging_id=? AND record_id=? AND aspect=''",
                (self.staging_id, record_id),
            ).fetchone()
            derived = list(
                dict.fromkeys([*(json.loads(prev[0]) if prev else []), *(derived_from or [])])
            )
            seq = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM vcs_staged WHERE staging_id=?",
                (self.staging_id,),
            ).fetchone()[0]
            conn.execute(
                """INSERT OR REPLACE INTO vcs_staged(staging_id, record_id, aspect, state, result_json,
                   derived_from_json, seq) VALUES (?, ?, '', 'resolved', ?, ?, ?)""",
                (self.staging_id, record_id, encode_opt(body), json.dumps(derived), seq),
            )

    def put(
        self, record_id: str, body: dict[str, Any], *, derived_from: Iterable[str] | None = None
    ) -> None:
        if not isinstance(body, dict):
            raise VcsError("record body must be an object")
        self._write(record_id, with_defaults(record_id, body), derived_from)

    def patch(
        self, record_id: str, ptr: str, value: Any, *, derived_from: Iterable[str] | None = None
    ) -> None:
        cur = self.get(record_id)
        if cur is MISSING:
            raise VcsError(f"cannot patch missing record {record_id!r}")
        self._write(record_id, set_ptr(cur, ptr, value), derived_from)

    def delete(self, record_id: str) -> None:
        self._write(record_id, MISSING, None)

    def abandon(self) -> None:
        with self.repo._tx() as conn:
            conn.execute(
                "UPDATE vcs_staging SET status='abandoned' WHERE staging_id=?", (self.staging_id,)
            )

    def commit(self, *, message: str = "", status: str = "complete") -> str:
        repo = self.repo
        with repo._tx() as conn:
            row = self._row(conn)
            if row["status"] not in ("open", "conflict"):
                raise VcsError(f"work area is {row['status']}")
            meta = row["meta"]
            base = row["base_commit"]
            staged = self._staged(conn)
            if row["target_ref"]:
                head = conn.execute(
                    "SELECT commit_id FROM vcs_refs WHERE name=?", (row["target_ref"],)
                ).fetchone()
                if head is None:
                    raise VcsError(f"branch {row['target_ref']!r} no longer exists")
                head = head[0]
            else:
                head = base
            s_base = repo._snapshot(conn, base)
            s_head = repo._snapshot(conn, head)
            result = dict(s_head)
            conflicts: list[dict[str, Any]] = []
            for rid, (body, _d) in staged.items():
                rtype = split_record_id(rid)[0]
                if head == base:
                    final = body
                else:
                    b = repo._body(conn, s_base.get(rid))
                    o = repo._body(conn, s_head.get(rid))
                    rows = merge_record(rtype, b, o, body)
                    bad = [r for r in rows if r["state"] == "conflict"]
                    if bad:
                        conflicts.extend({"record": rid, "aspect": r["aspect"]} for r in bad)
                        continue
                    final = apply_rows(o, rows)
                if final is MISSING:
                    result.pop(rid, None)
                else:
                    result[rid] = repo._put_object(conn, rtype, final)
            if conflicts:
                conn.execute(
                    "UPDATE vcs_staging SET status='conflict', meta_json=? WHERE staging_id=?",
                    (
                        canonical_json({**meta, "conflicts": conflicts, "moved_head": head}),
                        self.staging_id,
                    ),
                )
                conn.commit()
                raise ConflictError(
                    f"branch {row['target_ref']!r} moved and {len(conflicts)} aspect(s) conflict",
                    conflicts,
                )
            changes = {
                rid: result.get(rid)
                for rid in set(result) | set(s_head)
                if result.get(rid) != s_head.get(rid)
            }
            repo._validate(conn, result, changes)
            derivs: dict[str, dict[str, str | None]] = {}
            for rid, (_body, sources) in staged.items():
                if rid not in result or not sources:
                    continue
                missing = [s for s in sources if s not in result]
                if missing:
                    raise VcsError(f"{rid} derived_from records absent at commit: {missing[:5]}")
                derivs[rid] = {s: result[s] for s in sources}
            cid = repo._write_commit(
                conn,
                parents=[head],
                kind="edit" if meta.get("author_kind") == "human" else "run",
                author=self.principal.id,
                author_kind=meta.get("author_kind", "run"),
                changes=changes,
                message=message,
                status=status,
                run_id=meta.get("run_id"),
                pipeline=meta.get("pipeline"),
                inputs=meta.get("inputs"),
                meta={"work_area": self.staging_id, "base": base},
                derivations=derivs,
            )
            if row["target_ref"]:
                repo._move_ref(
                    conn,
                    row["target_ref"],
                    cid,
                    op="commit",
                    actor=self.principal.id,
                    expect_old=head,
                )
            else:
                repo._move_ref(
                    conn,
                    row["new_head"],
                    cid,
                    op="commit",
                    actor=self.principal.id,
                    meta={
                        "run_type": meta.get("run_type"),
                        "ingest_root": repo._root_of(conn, cid),
                        "parent_ref": None,
                        "owner": self.principal.id,
                        "status": "active",
                        "base": base,
                    },
                )
            conn.execute(
                "UPDATE vcs_staging SET status='committed', meta_json=? WHERE staging_id=?",
                (canonical_json({**meta, "commit_id": cid}), self.staging_id),
            )
            return cid


# --- promotion staging ----------------------------------------------------------


class Staging:
    """Promotion: stage changes at commit / record / aspect granularity, resolve
    conflicts, validate, commit once (design §5)."""

    def __init__(self, repo: Repository, principal: Principal, staging_id: str) -> None:
        self.repo = repo
        self.principal = principal
        self.staging_id = staging_id

    def _row(self, conn: sqlite3.Connection) -> dict[str, Any]:
        r = conn.execute(
            "SELECT * FROM vcs_staging WHERE staging_id=?", (self.staging_id,)
        ).fetchone()
        d = dict(r)
        d["meta"] = json.loads(d.pop("meta_json"))
        return d

    def _rows(self, conn: sqlite3.Connection, record_id: str | None = None) -> list[dict[str, Any]]:
        q = "SELECT * FROM vcs_staged WHERE staging_id=?"
        args: list[Any] = [self.staging_id]
        if record_id is not None:
            q += " AND record_id=?"
            args.append(record_id)
        out = []
        for r in conn.execute(q + " ORDER BY seq", args).fetchall():
            out.append(
                {
                    "record_id": r["record_id"],
                    "aspect": r["aspect"],
                    "state": r["state"],
                    "base": decode_opt(r["base_json"]),
                    "ours": decode_opt(r["ours_json"]),
                    "theirs": decode_opt(r["theirs_json"]),
                    "result": decode_opt(r["result_json"]),
                    "source_commit": r["source_commit"],
                    "resolution": r["resolution"],
                }
            )
        return out

    def _check_open(self, conn: sqlite3.Connection) -> dict[str, Any]:
        row = self._row(conn)
        if row["status"] != "open":
            raise VcsError(f"staging area is {row['status']}")
        return row

    def _ours(self, conn: sqlite3.Connection, record_id: str) -> Any:
        row = self._row(conn)
        snap = self.repo._snapshot(conn, row["base_commit"])
        body = self.repo._body(conn, snap.get(record_id))
        return apply_rows(body, self._rows(conn, record_id))

    def _stage_triplet(
        self,
        conn: sqlite3.Connection,
        record_id: str,
        base: Any,
        theirs: Any,
        *,
        source_commit: str,
        only: str | None = None,
    ) -> int:
        rtype = split_record_id(record_id)[0]
        ours = self._ours(conn, record_id)
        rows = merge_record(rtype, base, ours, theirs, only=only)
        seq = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM vcs_staged WHERE staging_id=?", (self.staging_id,)
        ).fetchone()[0]
        for r in rows:
            seq += 1
            conn.execute(
                """INSERT OR REPLACE INTO vcs_staged(staging_id, record_id, aspect, state, base_json,
                   ours_json, theirs_json, result_json, source_commit, resolution, seq)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    self.staging_id,
                    record_id,
                    r["aspect"],
                    r["state"],
                    encode_opt(r["base"]),
                    encode_opt(r["ours"]),
                    encode_opt(r["theirs"]),
                    encode_opt(r["result"]),
                    source_commit,
                    "auto" if r["state"] == "resolved" else None,
                    seq,
                ),
            )
        return len(rows)

    def _pick(
        self,
        commit: str,
        record_ids: Iterable[str] | None,
        *,
        only: str | None = None,
        invert: bool = False,
        id_map: dict[str, str] | None = None,
    ) -> int:
        repo = self.repo
        with repo._tx() as conn:
            self._check_open(conn)
            cid = repo._resolve(conn, commit)
            info = repo._commit_row(conn, cid)
            parent = info["parents"][0] if info["parents"] else None
            s_parent = repo._snapshot(conn, parent)
            s_commit = repo._snapshot(conn, cid)
            ids = list(record_ids) if record_ids is not None else list(repo._changes(conn, cid))
            n = 0
            for rid in ids:
                b = repo._body(conn, s_parent.get(rid))
                t = repo._body(conn, s_commit.get(rid))
                if invert:
                    b, t = t, b
                target_id = rid
                if id_map:
                    target_id = id_map.get(rid, rid)
                    b, t = _remap_ids(b, id_map), _remap_ids(t, id_map)
                n += self._stage_triplet(conn, target_id, b, t, source_commit=cid, only=only)
            return n

    def stage_commit(self, commit: str, *, id_map: dict[str, str] | None = None) -> int:
        """Cherry-pick a whole commit."""
        return self._pick(commit, None, id_map=id_map)

    def stage_record(
        self, commit: str, record_id: str, *, id_map: dict[str, str] | None = None
    ) -> int:
        """Cherry-pick one record's change from a commit."""
        return self._pick(commit, [record_id], id_map=id_map)

    def stage_aspect(self, commit: str, record_id: str, aspect: str) -> int:
        """Cherry-pick one aspect (JSON pointer) of one record's change."""
        return self._pick(commit, [record_id], only=aspect)

    def stage_revert(self, commit: str, record_id: str | None = None) -> int:
        """Stage the inverse of a commit (or of one record's change in it)."""
        return self._pick(commit, [record_id] if record_id else None, invert=True)

    def stage_merge(self, source: str, *, id_map: dict[str, str] | None = None) -> int:
        """Stage everything reachable from source relative to the merge base."""
        repo = self.repo
        with repo._tx() as conn:
            row = self._check_open(conn)
            src = repo._resolve(conn, source)
            mb = repo._merge_base(conn, row["base_commit"], src)
            s_base = repo._snapshot(conn, mb)
            s_src = repo._snapshot(conn, src)
            n = 0
            for rid in sorted(set(s_base) | set(s_src)):
                if s_base.get(rid) == s_src.get(rid):
                    continue
                b = repo._body(conn, s_base.get(rid))
                t = repo._body(conn, s_src.get(rid))
                target_id = rid
                if id_map:
                    target_id = id_map.get(rid, rid)
                    b, t = _remap_ids(b, id_map), _remap_ids(t, id_map)
                n += self._stage_triplet(conn, target_id, b, t, source_commit=src)
            meta = row["meta"]
            if src not in meta["extra_parents"]:
                meta["extra_parents"].append(src)
            conn.execute(
                "UPDATE vcs_staging SET meta_json=? WHERE staging_id=?",
                (canonical_json(meta), self.staging_id),
            )
            return n

    def staged(self) -> list[dict[str, Any]]:
        with self.repo._tx() as conn:
            return self._rows(conn)

    def conflicts(self) -> list[dict[str, Any]]:
        return [r for r in self.staged() if r["state"] == "conflict"]

    def resolve(self, record_id: str, aspect: str, choice: Any) -> None:
        """choice: 'ours' | 'theirs' | 'base' | {'value': <json>} | {'delete': True}."""
        with self.repo._tx() as conn:
            self._check_open(conn)
            rows = [r for r in self._rows(conn, record_id) if r["aspect"] == aspect]
            if not rows:
                raise VcsError(f"nothing staged for {record_id} {aspect!r}")
            r = rows[0]
            if choice in ("ours", "theirs", "base"):
                value, how = r[choice], choice
            elif isinstance(choice, dict) and "value" in choice:
                value, how = choice["value"], "edited"
            elif isinstance(choice, dict) and choice.get("delete"):
                value, how = MISSING, "edited"
            else:
                raise VcsError("choice must be ours|theirs|base|{'value': …}|{'delete': True}")
            conn.execute(
                """UPDATE vcs_staged SET state='resolved', result_json=?, resolution=?
                   WHERE staging_id=? AND record_id=? AND aspect=?""",
                (encode_opt(value), how, self.staging_id, record_id, aspect),
            )

    def unstage(self, record_id: str, aspect: str | None = None) -> None:
        with self.repo._tx() as conn:
            self._check_open(conn)
            if aspect is None:
                conn.execute(
                    "DELETE FROM vcs_staged WHERE staging_id=? AND record_id=?",
                    (self.staging_id, record_id),
                )
            else:
                conn.execute(
                    "DELETE FROM vcs_staged WHERE staging_id=? AND record_id=? AND aspect=?",
                    (self.staging_id, record_id, aspect),
                )

    def _result(
        self, conn: sqlite3.Connection
    ) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
        row = self._row(conn)
        s_head = self.repo._snapshot(conn, row["base_commit"])
        result = dict(s_head)
        bodies: dict[str, Any] = {}
        by_record: dict[str, list[dict[str, Any]]] = {}
        for r in self._rows(conn):
            by_record.setdefault(r["record_id"], []).append(r)
        for rid, rows in by_record.items():
            body = apply_rows(self.repo._body(conn, s_head.get(rid)), rows)
            bodies[rid] = body
            if body is MISSING:
                result.pop(rid, None)
            else:
                result[rid] = self.repo._put_object(conn, split_record_id(rid)[0], body)
        return s_head, result, bodies

    def validate(self) -> dict[str, list[str]]:
        """Whole-result validation (cross-aspect + referential). {} means valid."""
        with self.repo._tx() as conn:
            if any(r["state"] == "conflict" for r in self._rows(conn)):
                return {"__staging__": ["unresolved conflicts"]}
            s_head, result, _ = self._result(conn)
            changed = [
                rid for rid in set(result) | set(s_head) if result.get(rid) != s_head.get(rid)
            ]
            try:
                self.repo._validate(conn, result, changed)
            except RecordValidationError as exc:
                conn.rollback()
                return exc.errors
            conn.rollback()  # don't keep objects written for a dry run
            return {}

    def abandon(self) -> None:
        with self.repo._tx() as conn:
            conn.execute(
                "UPDATE vcs_staging SET status='abandoned' WHERE staging_id=?", (self.staging_id,)
            )

    def commit(self, *, message: str = "") -> str:
        repo = self.repo
        with repo._tx() as conn:
            row = self._check_open(conn)
            rows = self._rows(conn)
            bad = [r for r in rows if r["state"] == "conflict"]
            if bad:
                raise ConflictError(
                    f"{len(bad)} unresolved conflict(s)",
                    [{"record": r["record_id"], "aspect": r["aspect"]} for r in bad],
                )
            head = conn.execute(
                "SELECT commit_id FROM vcs_refs WHERE name=?", (row["target_ref"],)
            ).fetchone()[0]
            if head != row["base_commit"]:
                raise VcsError(
                    f"{row['target_ref']!r} moved since staging opened; open a new staging area and restage"
                )
            s_head, result, _bodies = self._result(conn)
            changes = {
                rid: result.get(rid)
                for rid in set(result) | set(s_head)
                if result.get(rid) != s_head.get(rid)
            }
            repo._validate(conn, result, changes)
            # derivations: union of the source commits' derivations for each changed record
            derivs: dict[str, dict[str, str | None]] = {}
            writers = repo._last_writers(conn, head, s_head)
            for rid in changes:
                if rid not in result:
                    continue
                srcs: dict[str, str | None] = {}
                origin = [
                    r["source_commit"] for r in rows if r["record_id"] == rid and r["source_commit"]
                ]
                for c in [*origin, writers.get(rid)]:
                    if not c:
                        continue
                    for sid, _sh in conn.execute(
                        "SELECT source_id, source_hash FROM vcs_derivations WHERE commit_id=? AND record_id=?",
                        (c, rid),
                    ).fetchall():
                        if sid in result:
                            srcs[sid] = result[sid]
                if srcs:
                    derivs[rid] = srcs
            picks = [
                {
                    "record": r["record_id"],
                    "aspect": r["aspect"],
                    "picked_from": r["source_commit"],
                    "resolution": r["resolution"],
                }
                for r in rows
            ]
            meta = row["meta"]
            kind = "merge" if meta.get("extra_parents") else "promotion"
            cid = repo._write_commit(
                conn,
                parents=[head, *meta.get("extra_parents", [])],
                kind=kind,
                author=self.principal.id,
                author_kind="human",
                changes=changes,
                message=message or meta.get("message", ""),
                meta={"staging": self.staging_id, "picks": picks},
                derivations=derivs,
            )
            repo._move_ref(
                conn, row["target_ref"], cid, op=kind, actor=self.principal.id, expect_old=head
            )
            conn.execute(
                "UPDATE vcs_staging SET status='committed', meta_json=? WHERE staging_id=?",
                (canonical_json({**meta, "commit_id": cid}), self.staging_id),
            )
            return cid


_SAFE_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/\-]*$")
