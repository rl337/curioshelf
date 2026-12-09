"""A project's catalogue in its own sqlite file: ``<project>/c23s/universes/<name>.sqlite``.

The file is the project's *universe*.  It holds the catalogue the importer writes (status ladder, kind templates,
entities and their cells) in ``pk_*`` tables, and projects the same rows into the c23s ``entities`` /
``entity_states`` / ``cells`` / ``artifacts`` tables so the Studio's universe views read them.  ``pk_*`` is the source
of truth; the c23s tables are rewritten from it on every save, in the same transaction.

A project that still has the older JSON catalogue (``config/kind_entities.json`` plus ``kinds`` in ``curioshelf.json``)
is migrated on first read: the sqlite file is written, then the JSON entity file is renamed ``.migrated``.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from curioshelf.c23s.store import _SCHEMA as C23S_SCHEMA
from curioshelf.project_kinds import KindEntity, ProjectKinds

_PK_SCHEMA = """
CREATE TABLE IF NOT EXISTS pk_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pk_kinds (kind_id TEXT PRIMARY KEY, body_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pk_entities (entity_id TEXT PRIMARY KEY, body_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pk_locales (locale_id TEXT PRIMARY KEY, body_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pk_strings (
    key TEXT NOT NULL, variant TEXT NOT NULL, locale TEXT NOT NULL, body_json TEXT NOT NULL,
    PRIMARY KEY (key, variant, locale)
);
CREATE INDEX IF NOT EXISTS pk_strings_locale ON pk_strings (locale);
"""
_BAD = re.compile(r"[^A-Za-z0-9_.-]+")


def universe_id(project_root: Path) -> str:
    """The project's universe id: its folder name, made safe for a file name."""
    name = _BAD.sub("-", Path(project_root).resolve().name).strip(".-") or "project"
    return name


def universes_dir(project_root: Path) -> Path:
    return Path(project_root) / "c23s" / "universes"


def db_path(project_root: Path) -> Path:
    return universes_dir(project_root) / f"{universe_id(project_root)}.sqlite"


def list_universes(project_root: Path) -> list[str]:
    d = universes_dir(project_root)
    return sorted(p.stem for p in d.glob("*.sqlite")) if d.is_dir() else []


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(C23S_SCHEMA + _PK_SCHEMA)
    return conn


def has_catalogue(project_root: Path) -> bool:
    path = db_path(project_root)
    if not path.is_file():
        return False
    with _connect(path) as conn:
        return (
            conn.execute("SELECT 1 FROM pk_meta WHERE key='status_ladder'").fetchone()
            is not None
        )


def load(project_root: Path) -> ProjectKinds:
    with _connect(db_path(project_root)) as conn:
        meta = {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT * FROM pk_meta")}
        pk = ProjectKinds.from_config_dict(
            {
                "status_ladder": meta.get("status_ladder"),
                "templates": {
                    r["kind_id"]: json.loads(r["body_json"])
                    for r in conn.execute("SELECT * FROM pk_kinds ORDER BY kind_id")
                },
            }
        )
        for r in conn.execute("SELECT * FROM pk_entities ORDER BY entity_id"):
            body = json.loads(r["body_json"])
            pk.entities[r["entity_id"]] = KindEntity.from_dict({**body, "id": r["entity_id"]})
        for r in conn.execute("SELECT * FROM pk_locales ORDER BY locale_id"):
            pk.locales[r["locale_id"]] = json.loads(r["body_json"])
        for r in conn.execute("SELECT * FROM pk_strings ORDER BY locale, key, variant"):
            pk.strings[(r["key"], r["variant"], r["locale"])] = json.loads(r["body_json"])
    return pk


def save(project_root: Path, kinds: ProjectKinds) -> None:
    conn = _connect(db_path(project_root))
    try:
        conn.execute("BEGIN IMMEDIATE")
        for t in ("pk_meta", "pk_kinds", "pk_entities", "pk_locales", "pk_strings", "cells", "entity_states", "entities"):
            conn.execute(f"DELETE FROM {t}")  # noqa: S608 - fixed names
        conn.execute("DELETE FROM artifacts WHERE jurisdiction='catalogue'")
        conn.execute(
            "INSERT INTO pk_meta VALUES ('status_ladder', ?)",
            (json.dumps(list(kinds.status_ladder)),),
        )
        conn.executemany(
            "INSERT INTO pk_kinds VALUES (?, ?)",
            [(k, json.dumps(t.to_dict(), sort_keys=True)) for k, t in sorted(kinds.templates.items())],
        )
        for eid, e in sorted(kinds.entities.items()):
            conn.execute(
                "INSERT INTO pk_entities VALUES (?, ?)",
                (eid, json.dumps(e.to_dict(), sort_keys=True)),
            )
            _project(conn, e)
        conn.executemany(
            "INSERT INTO pk_locales VALUES (?, ?)",
            [(i, json.dumps(d, sort_keys=True)) for i, d in sorted(kinds.locales.items())],
        )
        conn.executemany(
            "INSERT INTO pk_strings VALUES (?, ?, ?, ?)",
            [(k, v, loc, json.dumps(row, sort_keys=True)) for (k, v, loc), row in sorted(kinds.strings.items())],
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def _project(conn: sqlite3.Connection, e: KindEntity) -> None:
    """Mirror one entity into the c23s tables the Studio reads."""
    conn.execute(
        "INSERT INTO entities (entity_id, kind, significance_tier, display_name, aliases_json) VALUES (?,?,?,?,'[]')",
        (e.id, e.kind, e.status, e.name),
    )
    for state, cell in sorted(e.states.items()):
        conn.execute(
            "INSERT INTO entity_states (state_id, entity_id, label) VALUES (?,?,?)",
            (f"{e.id}:{state}", e.id, state),
        )
        artifacts: list[str] = []
        if cell and isinstance(cell, dict) and cell.get("sha256"):
            aid = f"sha256:{cell['sha256']}"
            conn.execute(
                "INSERT OR IGNORE INTO artifacts (artifact_id, kind, blob_hash, jurisdiction, meta_json) VALUES (?,?,?,?,?)",
                (aid, state, cell["sha256"], "catalogue", json.dumps(cell, sort_keys=True)),
            )
            artifacts = [aid]
        conn.execute(
            "INSERT INTO cells (cell_id, entity_id, state_id, status, artifact_ids_json) VALUES (?,?,?,?,?)",
            (
                f"{e.id}:{state}",
                e.id,
                f"{e.id}:{state}",
                e.status if artifacts else "empty",
                json.dumps(artifacts),
            ),
        )


def migrate_legacy(project_root: Path, legacy: ProjectKinds) -> None:
    """Write ``legacy`` (read from the JSON files) into the sqlite catalogue and retire the JSON entity file."""
    save(project_root, legacy)
    store = Path(project_root) / "config" / "kind_entities.json"
    if store.is_file():
        store.rename(store.with_suffix(".json.migrated"))


def as_dict(kinds: ProjectKinds) -> dict[str, Any]:  # for tests
    return kinds.to_store_dict()
