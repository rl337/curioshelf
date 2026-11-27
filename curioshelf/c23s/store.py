"""SQLite c23s store (thin; ADR 001–005)."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curioshelf.c23s import paths as c23s_paths

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
  entity_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  significance_tier TEXT NOT NULL,
  display_name TEXT,
  aliases_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS entity_states (
  state_id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL REFERENCES entities(entity_id),
  label TEXT NOT NULL,
  event_id TEXT,
  rationale TEXT,
  continuity_significant INTEGER NOT NULL DEFAULT 1,
  reveal_order INTEGER
);

CREATE TABLE IF NOT EXISTS narrative_events (
  event_id TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  chronology_order INTEGER,
  reveal_order INTEGER,
  payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS milestones (
  milestone_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  scope_json TEXT NOT NULL,
  release_gates_json TEXT NOT NULL DEFAULT '[]',
  cg_checkpoint_id TEXT,
  status TEXT NOT NULL DEFAULT 'open',
  created_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS coverage_attestations (
  attestation_id TEXT PRIMARY KEY,
  partition_id TEXT NOT NULL,
  aspect TEXT NOT NULL,
  status TEXT NOT NULL,
  body TEXT,
  created_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS story_edges (
  edge_id TEXT PRIMARY KEY,
  from_kind TEXT NOT NULL,
  from_id TEXT NOT NULL,
  to_kind TEXT NOT NULL,
  to_id TEXT NOT NULL,
  relation TEXT NOT NULL,
  via_partition_ids_json TEXT NOT NULL DEFAULT '[]',
  meta_json TEXT NOT NULL DEFAULT '{}',
  UNIQUE(from_kind, from_id, to_kind, to_id, relation)
);

CREATE TABLE IF NOT EXISTS questions (
  question_id TEXT PRIMARY KEY,
  cell_id TEXT,
  status TEXT NOT NULL,
  parent_id TEXT,
  payload_json TEXT NOT NULL DEFAULT '{}',
  criteria_json TEXT,
  evaluations_json TEXT NOT NULL DEFAULT '[]',
  selection_json TEXT,
  visited_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS cells (
  cell_id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL,
  state_id TEXT NOT NULL,
  status TEXT NOT NULL,
  question_id TEXT,
  artifact_ids_json TEXT NOT NULL DEFAULT '[]',
  packages_json TEXT NOT NULL DEFAULT '{}',
  UNIQUE(entity_id, state_id)
);

CREATE TABLE IF NOT EXISTS work_orders (
  work_order_id TEXT PRIMARY KEY,
  origin TEXT NOT NULL,
  status TEXT NOT NULL,
  entity_id TEXT,
  state_id TEXT,
  question_id TEXT,
  upstream_request_id TEXT,
  narrative_need TEXT,
  claimed_by TEXT,
  waiver_rationale TEXT,
  coalesce_key TEXT
);

CREATE TABLE IF NOT EXISTS upstream_requests (
  request_id TEXT PRIMARY KEY,
  principal_id TEXT NOT NULL,
  bible_ref TEXT,
  narrative_need TEXT NOT NULL,
  status TEXT NOT NULL,
  work_order_id TEXT,
  coalesce_key TEXT,
  rejection_rationale TEXT,
  fulfilled_cell_id TEXT,
  notify_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS artifacts (
  artifact_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  blob_hash TEXT,
  jurisdiction TEXT NOT NULL,
  meta_json TEXT NOT NULL DEFAULT '{}',
  idempotency_key TEXT UNIQUE,
  bible_ref TEXT,
  stale INTEGER NOT NULL DEFAULT 0,
  depends_on_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS release_manifests (
  tag TEXT PRIMARY KEY,
  jurisdiction TEXT NOT NULL,
  bible_ref TEXT,
  entries_json TEXT NOT NULL,
  created_by TEXT NOT NULL,
  lineage_id TEXT
);

CREATE TABLE IF NOT EXISTS creative_checkpoints (
  checkpoint_id TEXT PRIMARY KEY,
  parent_id TEXT,
  graph_json TEXT NOT NULL,
  authoritative INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS editorial_checkpoints (
  checkpoint_id TEXT PRIMARY KEY,
  parent_id TEXT,
  lineage_id TEXT NOT NULL,
  bible_ref TEXT,
  label TEXT,
  payload_json TEXT NOT NULL DEFAULT '{}',
  authoritative INTEGER NOT NULL DEFAULT 1,
  created_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS checkpoint_bookmarks (
  alias TEXT PRIMARY KEY,
  checkpoint_kind TEXT NOT NULL,
  checkpoint_id TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conflicts (
  conflict_id TEXT PRIMARY KEY,
  status TEXT NOT NULL,
  participants_json TEXT NOT NULL,
  payload_json TEXT NOT NULL DEFAULT '{}',
  visited_json TEXT NOT NULL DEFAULT '[]',
  diagnostics_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS claims (
  claim_id TEXT PRIMARY KEY,
  entity_id TEXT,
  claim_class TEXT NOT NULL,
  body TEXT NOT NULL,
  evidence_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'proposed',
  supersedes_id TEXT,
  revision INTEGER NOT NULL DEFAULT 1,
  created_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS source_partitions (
  partition_id TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invalidated_bible_refs (
  tag TEXT PRIMARY KEY,
  reason TEXT NOT NULL
);
"""


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _migrate_story_edges(conn: sqlite3.Connection) -> None:
    """Add EA-16 columns / uniqueness on stores created before containment edges."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(story_edges)").fetchall()}
    if "via_partition_ids_json" not in cols:
        conn.execute(
            "ALTER TABLE story_edges ADD COLUMN via_partition_ids_json TEXT NOT NULL DEFAULT '[]'"
        )
    if "meta_json" not in cols:
        conn.execute(
            "ALTER TABLE story_edges ADD COLUMN meta_json TEXT NOT NULL DEFAULT '{}'"
        )
    try:
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS story_edges_endpoint_relation
            ON story_edges(from_kind, from_id, to_kind, to_id, relation)
            """
        )
    except sqlite3.IntegrityError:
        pass
    conn.commit()


@dataclass
class C23sStore:
    db_path: Path

    def connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        _migrate_story_edges(conn)
        return conn

    @classmethod
    def default(cls) -> C23sStore:
        c23s_paths.ensure_c23s_dir()
        db = c23s_paths.DEFAULT_DB
        if db is None:
            raise RuntimeError(
                "c23s paths.DEFAULT_DB is not configured; call paths.configure(...)"
            )
        return cls(db)

    @classmethod
    def ephemeral(cls, path: Path) -> C23sStore:
        return cls(path)


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}
