"""Milestones, narrative events, coverage (VD-01, EA-03, XT-*)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from curioshelf.c23s.authz import Principal
from curioshelf.c23s.store import _uid, row_to_dict


class NarrativeMixin:
    """Mixed into C23s."""

    def _conn(self) -> sqlite3.Connection:
        raise NotImplementedError

    def create_milestone(
        self,
        principal: Principal,
        *,
        scope: dict[str, Any],
        release_gates: list[str] | None = None,
        kind: str = "visual_dev_bible",
    ) -> dict[str, Any]:
        """VD-01 — open bible milestone; XT coverage is a release gate."""
        principal.require("publish", "visual_dev")
        gates = list(release_gates or [])
        if "xt_coverage" not in gates:
            gates.append("xt_coverage")
        # Ensure CG checkpoint_0
        self.initiate_convergence_graph(principal)  # type: ignore[attr-defined]
        mid = _uid("ms")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO milestones(
                  milestone_id, kind, scope_json, release_gates_json,
                  cg_checkpoint_id, status, created_by
                ) VALUES (?, ?, ?, ?, 'checkpoint_0', 'open', ?)
                """,
                (
                    mid,
                    kind,
                    json.dumps(scope),
                    json.dumps(gates),
                    principal.id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM milestones WHERE milestone_id=?", (mid,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def get_milestone(self, milestone_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            return row_to_dict(
                conn.execute(
                    "SELECT * FROM milestones WHERE milestone_id=?", (milestone_id,)
                ).fetchone()
            )

    def add_narrative_event(
        self,
        principal: Principal,
        *,
        label: str,
        chronology_order: int | None = None,
        reveal_order: int | None = None,
        event_id: str | None = None,
    ) -> dict[str, Any]:
        """EA-03 — chronology vs reveal order."""
        principal.require("propose", "shared_knowledge")
        eid = event_id or _uid("evt")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO narrative_events(
                  event_id, label, chronology_order, reveal_order
                ) VALUES (?, ?, ?, ?)
                """,
                (eid, label, chronology_order, reveal_order),
            )
            row = conn.execute(
                "SELECT * FROM narrative_events WHERE event_id=?", (eid,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def add_source_partition(
        self,
        principal: Principal,
        *,
        label: str,
        content_hash: str,
        status: str = "open",
        partition_id: str | None = None,
    ) -> dict[str, Any]:
        """XT-01 — partition manuscript."""
        principal.require("propose", "shared_knowledge")
        pid = partition_id or _uid("part")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO source_partitions(partition_id, label, content_hash, status)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(partition_id) DO UPDATE SET
                  label=excluded.label,
                  content_hash=excluded.content_hash,
                  status=excluded.status
                """,
                (pid, label, content_hash, status),
            )
            row = conn.execute(
                "SELECT * FROM source_partitions WHERE partition_id=?", (pid,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def attest_coverage(
        self,
        principal: Principal,
        *,
        partition_id: str,
        aspect: str,
        status: str,
        body: str | None = None,
    ) -> dict[str, Any]:
        """XT-02/03 — discovery or negative attestation."""
        principal.require("propose", "shared_knowledge")
        if status not in ("covered", "negative", "reopened", "ambiguous"):
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"bad coverage status {status}")
        aid = _uid("cov")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO coverage_attestations(
                  attestation_id, partition_id, aspect, status, body, created_by
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (aid, partition_id, aspect, status, body, principal.id),
            )
            row = conn.execute(
                "SELECT * FROM coverage_attestations WHERE attestation_id=?", (aid,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def xt_coverage_complete(self, *, required_aspects: list[str]) -> bool:
        """True if every required aspect has covered|negative for all partitions."""
        with self._conn() as conn:
            parts = [
                r["partition_id"]
                for r in conn.execute("SELECT partition_id FROM source_partitions").fetchall()
            ]
            if not parts:
                return False
            for pid in parts:
                for aspect in required_aspects:
                    row = conn.execute(
                        """
                        SELECT 1 FROM coverage_attestations
                        WHERE partition_id=? AND aspect=?
                          AND status IN ('covered','negative')
                        LIMIT 1
                        """,
                        (pid, aspect),
                    ).fetchone()
                    if not row:
                        return False
        return True

    def reopen_coverage(
        self, principal: Principal, *, partition_id: str, aspect: str, body: str
    ) -> dict[str, Any]:
        """XT-04 — re-open on late find."""
        return self.attest_coverage(
            principal,
            partition_id=partition_id,
            aspect=aspect,
            status="reopened",
            body=body,
        )
