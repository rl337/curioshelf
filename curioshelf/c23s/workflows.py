"""WorkOrder / UpstreamRequest / CG workflow helpers (VW-*, RQ-*, CG-08/14/15)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from curioshelf.c23s.authz import AuthzError, Principal
from curioshelf.c23s.store import _uid, row_to_dict


class WorkflowsMixin:
    """Mixed into C23s."""

    def _conn(self) -> sqlite3.Connection:
        raise NotImplementedError

    # --- board / list ---

    def list_work_orders(
        self, *, status: str | None = None, origin: str | None = None
    ) -> list[dict[str, Any]]:
        """RQ-11 — fair board of visual_dev_plan + upstream_request."""
        with self._conn() as conn:
            q = "SELECT * FROM work_orders WHERE 1=1"
            args: list[Any] = []
            if status:
                q += " AND status=?"
                args.append(status)
            if origin:
                q += " AND origin=?"
                args.append(origin)
            rows = conn.execute(q + " ORDER BY rowid", args).fetchall()
        return [row_to_dict(r) for r in rows]  # type: ignore[misc]

    def get_work_order(self, work_order_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            return row_to_dict(
                conn.execute(
                    "SELECT * FROM work_orders WHERE work_order_id=?",
                    (work_order_id,),
                ).fetchone()
            )

    def get_upstream_request(self, request_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            return row_to_dict(
                conn.execute(
                    "SELECT * FROM upstream_requests WHERE request_id=?",
                    (request_id,),
                ).fetchone()
            )

    # --- VW-PL-05 ambiguous ---

    def mark_needs_clarification(
        self, principal: Principal, work_order_id: str, *, reason: str
    ) -> dict[str, Any]:
        """VW-PL-05 — ambiguous mapping blocks art until placement clear."""
        principal.require("propose", "visual_dev")
        with self._conn() as conn:
            wo = conn.execute(
                "SELECT * FROM work_orders WHERE work_order_id=?", (work_order_id,)
            ).fetchone()
            if not wo:
                from curioshelf.c23s.api import C23sError

                raise C23sError(f"unknown work order {work_order_id}")
            conn.execute(
                """
                UPDATE work_orders
                SET status='needs_clarification', narrative_need=COALESCE(narrative_need,'') || ?
                WHERE work_order_id=?
                """,
                (f" [clarify: {reason}]", work_order_id),
            )
            if wo["upstream_request_id"]:
                conn.execute(
                    "UPDATE upstream_requests SET status='needs_clarification' WHERE request_id=?",
                    (wo["upstream_request_id"],),
                )
            return row_to_dict(
                conn.execute(
                    "SELECT * FROM work_orders WHERE work_order_id=?", (work_order_id,)
                ).fetchone()
            )  # type: ignore[return-value]

    # --- RQ-03 triage ---

    def triage_accept_placement(
        self,
        principal: Principal,
        request_id: str,
        *,
        entity_id: str,
        state_id: str,
    ) -> dict[str, Any]:
        """RQ-03 — accept only after place_cell succeeds → unresolved leaf."""
        principal.require("approve", "shared_knowledge")
        req = self.get_upstream_request(request_id)
        if not req:
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"unknown request {request_id}")
        placed = self.place_cell(  # type: ignore[attr-defined]
            principal,
            entity_id=entity_id,
            state_id=state_id,
            work_order_id=req["work_order_id"],
        )
        with self._conn() as conn:
            conn.execute(
                "UPDATE upstream_requests SET status='accepted' WHERE request_id=?",
                (request_id,),
            )
            conn.execute(
                "UPDATE work_orders SET status='placed' WHERE work_order_id=?",
                (req["work_order_id"],),
            )
        return {
            "request": self.get_upstream_request(request_id),
            "cell": placed["cell"],
            "question": placed["question"],
        }

    def triage_reject(
        self, principal: Principal, request_id: str, *, rationale: str
    ) -> dict[str, Any]:
        """RQ-03 / RQ-08 — reject with rationale (evidence cites for source conflict)."""
        if not (
            principal.can("approve", "shared_knowledge")
            or principal.can("propose", "visual_dev")
        ):
            raise AuthzError(f"{principal.id} cannot reject UpstreamRequest")
        if not rationale.strip():
            from curioshelf.c23s.api import C23sError

            raise C23sError("rejection requires rationale")
        with self._conn() as conn:
            req = conn.execute(
                "SELECT * FROM upstream_requests WHERE request_id=?", (request_id,)
            ).fetchone()
            if not req:
                from curioshelf.c23s.api import C23sError

                raise C23sError(f"unknown request {request_id}")
            conn.execute(
                """
                UPDATE upstream_requests
                SET status='rejected', rejection_rationale=?
                WHERE request_id=?
                """,
                (rationale, request_id),
            )
            conn.execute(
                "UPDATE work_orders SET status='rejected' WHERE work_order_id=?",
                (req["work_order_id"],),
            )
        return self.get_upstream_request(request_id)  # type: ignore[return-value]

    # --- RQ-04 fulfill / RQ-05 notify ---

    def claim_work_order(self, principal: Principal, work_order_id: str) -> dict[str, Any]:
        """VW-02 — claim only after placement."""
        principal.require("propose", "visual_dev")
        wo = self.get_work_order(work_order_id)
        if not wo:
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"unknown work order {work_order_id}")
        if wo["status"] in ("needs_placement", "needs_clarification"):
            from curioshelf.c23s.api import C23sError

            raise C23sError("claim without placement invalid (VW-02)")
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE work_orders SET status='claimed', claimed_by=?
                WHERE work_order_id=?
                """,
                (principal.id, work_order_id),
            )
        return self.get_work_order(work_order_id)  # type: ignore[return-value]

    def fulfill_work_order(
        self,
        principal: Principal,
        work_order_id: str,
        *,
        cell_id: str,
        artifact_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """RQ-04 / VW-02 — fulfill with cell + artifacts after promote."""
        principal.require("approve", "shared_knowledge")
        with self._conn() as conn:
            wo = conn.execute(
                "SELECT * FROM work_orders WHERE work_order_id=?", (work_order_id,)
            ).fetchone()
            if not wo:
                from curioshelf.c23s.api import C23sError

                raise C23sError(f"unknown work order {work_order_id}")
            cell = conn.execute(
                "SELECT * FROM cells WHERE cell_id=? AND status='resolved'", (cell_id,)
            ).fetchone()
            if not cell:
                from curioshelf.c23s.api import C23sError

                raise C23sError("fulfill requires resolved cell")
            if artifact_ids:
                conn.execute(
                    "UPDATE cells SET artifact_ids_json=? WHERE cell_id=?",
                    (json.dumps(artifact_ids), cell_id),
                )
            conn.execute(
                "UPDATE work_orders SET status='fulfilled' WHERE work_order_id=?",
                (work_order_id,),
            )
            notify = {
                "fulfilled": True,
                "cell_id": cell_id,
                "artifact_ids": artifact_ids or [],
            }
            if wo["upstream_request_id"]:
                conn.execute(
                    """
                    UPDATE upstream_requests
                    SET status='fulfilled', fulfilled_cell_id=?, notify_json=?
                    WHERE request_id=?
                    """,
                    (
                        cell_id,
                        json.dumps(notify),
                        wo["upstream_request_id"],
                    ),
                )
            wo_out = row_to_dict(
                conn.execute(
                    "SELECT * FROM work_orders WHERE work_order_id=?",
                    (work_order_id,),
                ).fetchone()
            )
            req_out = None
            if wo["upstream_request_id"]:
                req_out = row_to_dict(
                    conn.execute(
                        "SELECT * FROM upstream_requests WHERE request_id=?",
                        (wo["upstream_request_id"],),
                    ).fetchone()
                )
            return {
                "work_order": wo_out,
                "request": req_out,
                "notify": notify,
            }

    def remount_bible(
        self, principal: Principal, *, old_bible_ref: str, new_bible_ref: str
    ) -> dict[str, str]:
        """RQ-05 — explicit remount; old pin unchanged unless caller switches."""
        if not (
            principal.can("propose", "comic") or principal.can("propose", "animation")
        ):
            raise AuthzError(f"{principal.id} cannot remount bible")
        if self.get_release(new_bible_ref) is None:  # type: ignore[attr-defined]
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"unknown bible_ref tag: {new_bible_ref}")
        # Explicit only — does not mutate old release
        return {"previous_pin": old_bible_ref, "active_pin": new_bible_ref}

    # --- VW-03 waive / gate ---

    def waive_work_order(
        self, principal: Principal, work_order_id: str, *, rationale: str
    ) -> dict[str, Any]:
        principal.require("approve", "visual_dev")
        if not rationale.strip():
            from curioshelf.c23s.api import C23sError

            raise C23sError("waive requires rationale")
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE work_orders
                SET status='waived', waiver_rationale=?
                WHERE work_order_id=?
                """,
                (rationale, work_order_id),
            )
        return self.get_work_order(work_order_id)  # type: ignore[return-value]

    def open_milestone_blockers(self) -> list[dict[str, Any]]:
        """WorkOrders that block bible publish (VW-03)."""
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM work_orders
                WHERE status IN (
                  'needs_placement','needs_clarification','placed','claimed'
                )
                """
            ).fetchall()
        return [row_to_dict(r) for r in rows]  # type: ignore[misc]

    # --- VW-04 rework ---

    def open_rework_order(
        self, principal: Principal, *, entity_id: str, state_id: str, rationale: str
    ) -> dict[str, Any]:
        """VW-04 — visual_dev_rework → place path again."""
        principal.require("propose", "visual_dev")
        wo = self.create_work_order(  # type: ignore[attr-defined]
            principal,
            origin="visual_dev_rework",
            entity_id=entity_id,
            state_id=state_id,
            narrative_need=rationale,
        )
        # Re-open cell as unresolved leaf
        placed = self.place_cell(  # type: ignore[attr-defined]
            principal,
            entity_id=entity_id,
            state_id=state_id,
            work_order_id=wo["work_order_id"],
        )
        return {"work_order": self.get_work_order(wo["work_order_id"]), **placed}

    # --- CG-08 / CG-14 ---

    def select_next_conflict(self, principal: Principal) -> str | None:
        """CG-08 — conflict reconciliation preferred over ordinary."""
        principal.require("read", "visual_dev")
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT conflict_id FROM conflicts
                WHERE status IN ('queued','open')
                ORDER BY rowid LIMIT 1
                """
            ).fetchone()
        return row["conflict_id"] if row else None

    def create_creative_checkpoint(
        self, principal: Principal, *, label: str | None = None
    ) -> dict[str, Any]:
        """CG-14 — atomic after empty conflict queue; snapshots open WOs."""
        principal.require("approve", "visual_dev")
        if not self.conflict_queue_empty():  # type: ignore[attr-defined]
            from curioshelf.c23s.api import C23sError

            raise C23sError("cannot checkpoint while conflicts queued (CG-14)")
        if self.has_escalated_conflicts():  # type: ignore[attr-defined]
            from curioshelf.c23s.api import C23sError

            raise C23sError("cannot checkpoint while conflicts escalated (CG-12)")
        cid = _uid("ccp")
        with self._conn() as conn:
            open_wo = [
                r["work_order_id"]
                for r in conn.execute(
                    """
                    SELECT work_order_id FROM work_orders
                    WHERE status IN (
                      'needs_placement','needs_clarification','placed','claimed'
                    )
                    """
                ).fetchall()
            ]
            frontier = [
                r["question_id"]
                for r in conn.execute(
                    "SELECT question_id FROM questions WHERE status='unresolved'"
                ).fetchall()
            ]
            parent = conn.execute(
                """
                SELECT checkpoint_id FROM creative_checkpoints
                WHERE authoritative=1 ORDER BY rowid DESC LIMIT 1
                """
            ).fetchone()
            conn.execute(
                "UPDATE creative_checkpoints SET authoritative=0 WHERE authoritative=1"
            )
            graph = {
                "frontier": frontier,
                "open_work_orders": open_wo,
                "label": label,
                "conflicts": [],
            }
            conn.execute(
                """
                INSERT INTO creative_checkpoints(
                  checkpoint_id, parent_id, graph_json, authoritative
                ) VALUES (?, ?, ?, 1)
                """,
                (cid, parent["checkpoint_id"] if parent else None, json.dumps(graph)),
            )
            row = conn.execute(
                "SELECT * FROM creative_checkpoints WHERE checkpoint_id=?", (cid,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def rewind_creative_checkpoint(
        self, principal: Principal, checkpoint_id: str
    ) -> dict[str, Any]:
        """VW-PL-06 / RQ-10 — restore frontier; drop later unresolved leaves."""
        principal.require("approve", "visual_dev")
        with self._conn() as conn:
            cp = conn.execute(
                "SELECT * FROM creative_checkpoints WHERE checkpoint_id=?",
                (checkpoint_id,),
            ).fetchone()
            if not cp:
                from curioshelf.c23s.api import C23sError

                raise C23sError(f"unknown creative checkpoint {checkpoint_id}")
            graph = json.loads(cp["graph_json"])
            kept = set(graph.get("frontier") or [])
            # Drop questions not in snapshot
            for row in conn.execute(
                "SELECT question_id FROM questions WHERE status='unresolved'"
            ).fetchall():
                if row["question_id"] not in kept:
                    conn.execute(
                        "UPDATE questions SET status='dropped_on_rewind' WHERE question_id=?",
                        (row["question_id"],),
                    )
            # Restore WO statuses for snapshotted open orders → needs_placement
            for wid in graph.get("open_work_orders") or []:
                conn.execute(
                    """
                    UPDATE work_orders SET status='needs_placement'
                    WHERE work_order_id=? AND status NOT IN ('fulfilled','waived','rejected')
                    """,
                    (wid,),
                )
            conn.execute(
                "UPDATE creative_checkpoints SET authoritative=0 WHERE authoritative=1"
            )
            conn.execute(
                "UPDATE creative_checkpoints SET authoritative=1 WHERE checkpoint_id=?",
                (checkpoint_id,),
            )
            row = conn.execute(
                "SELECT * FROM creative_checkpoints WHERE checkpoint_id=?",
                (checkpoint_id,),
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    # --- CM-CM-08 invalidation ---

    def mark_artifact_stale(
        self, principal: Principal, artifact_id: str, *, reason: str
    ) -> dict[str, Any]:
        principal.require("propose", "shared_knowledge")
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,)
            ).fetchone()
            if not row:
                from curioshelf.c23s.api import C23sError

                raise C23sError(f"unknown artifact {artifact_id}")
            meta = json.loads(row["meta_json"] or "{}")
            meta["stale_reason"] = reason
            conn.execute(
                "UPDATE artifacts SET stale=1, meta_json=? WHERE artifact_id=?",
                (json.dumps(meta), artifact_id),
            )
            for dep_row in conn.execute("SELECT * FROM artifacts").fetchall():
                deps = json.loads(dep_row["depends_on_json"] or "[]")
                if artifact_id in deps:
                    conn.execute(
                        "UPDATE artifacts SET stale=1 WHERE artifact_id=?",
                        (dep_row["artifact_id"],),
                    )
            return row_to_dict(
                conn.execute(
                    "SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,)
                ).fetchone()
            )  # type: ignore[return-value]

    def set_artifact_deps(
        self, principal: Principal, artifact_id: str, depends_on: list[str]
    ) -> None:
        principal.require("propose", "shared_knowledge")
        with self._conn() as conn:
            conn.execute(
                "UPDATE artifacts SET depends_on_json=? WHERE artifact_id=?",
                (json.dumps(depends_on), artifact_id),
            )
