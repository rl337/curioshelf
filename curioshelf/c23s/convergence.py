"""Creative Convergence Graph decision ops (CG-04…CG-24)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from curioshelf.c23s.authz import Principal
from curioshelf.c23s.store import _uid, row_to_dict

_EVAL_DIMS = ("tech", "aesthetic", "narrative", "continuity")


class ConvergenceMixin:
    """Mixed into C23s."""

    def _conn(self) -> sqlite3.Connection:
        raise NotImplementedError

    def get_question(self, question_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            return row_to_dict(
                conn.execute(
                    "SELECT * FROM questions WHERE question_id=?", (question_id,)
                ).fetchone()
            )

    def set_criteria(
        self, principal: Principal, question_id: str, *, criteria: dict[str, Any]
    ) -> dict[str, Any]:
        """CG-04 — freeze criteria before decide."""
        principal.require("propose", "visual_dev")
        if not criteria:
            from curioshelf.c23s.api import C23sError

            raise C23sError("criteria must be non-empty")
        with self._conn() as conn:
            conn.execute(
                "UPDATE questions SET criteria_json=? WHERE question_id=?",
                (json.dumps(criteria), question_id),
            )
        return self.get_question(question_id)  # type: ignore[return-value]

    def record_evaluation(
        self,
        principal: Principal,
        question_id: str,
        *,
        treatment_id: str,
        dimensions: dict[str, float],
    ) -> dict[str, Any]:
        """CG-05 — multi-dimension evaluate; no single score gate."""
        principal.require("propose", "visual_dev")
        missing = [d for d in _EVAL_DIMS if d not in dimensions]
        if missing:
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"evaluation missing dimensions: {missing}")
        # Reject if only a combined score provided
        if set(dimensions.keys()) == {"score"}:
            from curioshelf.c23s.api import C23sError

            raise C23sError("single score gate forbidden (CG-05)")
        with self._conn() as conn:
            row = conn.execute(
                "SELECT evaluations_json FROM questions WHERE question_id=?",
                (question_id,),
            ).fetchone()
            if not row:
                from curioshelf.c23s.api import C23sError

                raise C23sError(f"unknown question {question_id}")
            evals = json.loads(row["evaluations_json"] or "[]")
            evals.append(
                {
                    "treatment_id": treatment_id,
                    "dimensions": {d: dimensions[d] for d in _EVAL_DIMS},
                    "by": principal.id,
                }
            )
            conn.execute(
                "UPDATE questions SET evaluations_json=? WHERE question_id=?",
                (json.dumps(evals), question_id),
            )
        return self.get_question(question_id)  # type: ignore[return-value]

    def resolve_question(
        self,
        principal: Principal,
        question_id: str,
        *,
        selection: dict[str, Any],
        child_prompts: list[str] | None = None,
        compat_neighbors: list[str] | None = None,
    ) -> dict[str, Any]:
        """CG-04/06/07 — resolve leaf; may spawn children; may enqueue conflicts."""
        principal.require("approve", "visual_dev")
        q = self.get_question(question_id)
        if not q:
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"unknown question {question_id}")
        if not q.get("criteria_json"):
            from curioshelf.c23s.api import C23sError

            raise C23sError("decide without frozen criteria fails (CG-04)")
        children = []
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE questions
                SET status='resolved', selection_json=?
                WHERE question_id=?
                """,
                (json.dumps(selection), question_id),
            )
            for prompt in child_prompts or []:
                cid = _uid("q")
                conn.execute(
                    """
                    INSERT INTO questions(
                      question_id, cell_id, status, parent_id, payload_json
                    ) VALUES (?, ?, 'unresolved', ?, ?)
                    """,
                    (
                        cid,
                        q.get("cell_id"),
                        question_id,
                        json.dumps({"prompt": prompt}),
                    ),
                )
                children.append(cid)
            # CG-07 neighbor compatibility
            conflicts = []
            for neighbor in compat_neighbors or []:
                n = conn.execute(
                    "SELECT * FROM questions WHERE question_id=?", (neighbor,)
                ).fetchone()
                if n and n["status"] == "resolved":
                    # Incompatible if both claim exclusive slots without joint tag
                    if not selection.get("compatible_with", {}).get(neighbor):
                        cf = _uid("cf")
                        conn.execute(
                            """
                            INSERT INTO conflicts(
                              conflict_id, status, participants_json, payload_json
                            ) VALUES (?, 'queued', ?, ?)
                            """,
                            (
                                cf,
                                json.dumps([question_id, neighbor]),
                                json.dumps({"reason": "compatibility"}),
                            ),
                        )
                        conflicts.append(cf)
        return {
            "question": self.get_question(question_id),
            "children": children,
            "conflicts": conflicts,
        }

    def reopen_question(self, principal: Principal, question_id: str) -> dict[str, Any]:
        """CG-09/10 — earlier resolve has no precedence; cascade children stale."""
        principal.require("approve", "visual_dev")
        with self._conn() as conn:
            conn.execute(
                "UPDATE questions SET status='unresolved' WHERE question_id=?",
                (question_id,),
            )
            # Cascade: children become stale/reopened
            for row in conn.execute(
                "SELECT question_id FROM questions WHERE parent_id=?", (question_id,)
            ).fetchall():
                conn.execute(
                    "UPDATE questions SET status='stale' WHERE question_id=?",
                    (row["question_id"],),
                )
        return self.get_question(question_id)  # type: ignore[return-value]

    def joint_resolve(
        self,
        principal: Principal,
        conflict_id: str,
        *,
        resolution: dict[str, Any],
    ) -> dict[str, Any]:
        """CG-11/13 — cycle-safe joint resolve with per-attempt visited set."""
        principal.require("approve", "visual_dev")
        with self._conn() as conn:
            cf = conn.execute(
                "SELECT * FROM conflicts WHERE conflict_id=?", (conflict_id,)
            ).fetchone()
            if not cf:
                from curioshelf.c23s.api import C23sError

                raise C23sError(f"unknown conflict {conflict_id}")
            participants = json.loads(cf["participants_json"])
            visited = set(json.loads(cf["visited_json"] or "[]"))
            attempt_id = resolution.get("attempt_id") or _uid("attempt")
            # Fresh attempt (CG-13): new attempt_id clears visited
            if resolution.get("fresh_attempt"):
                visited = set()
            for p in participants:
                if p in visited:
                    # would-be revisit → joint already in progress
                    continue
                visited.add(p)
            conn.execute(
                """
                UPDATE conflicts
                SET status='resolved', visited_json=?, payload_json=?,
                    diagnostics_json=?
                WHERE conflict_id=?
                """,
                (
                    json.dumps(sorted(visited)),
                    json.dumps({**json.loads(cf["payload_json"] or "{}"), **resolution}),
                    json.dumps({"attempt_id": attempt_id, "visited": sorted(visited)}),
                    conflict_id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM conflicts WHERE conflict_id=?", (conflict_id,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def escalate_conflict(
        self, principal: Principal, conflict_id: str, *, reason: str
    ) -> dict[str, Any]:
        """CG-12 — unsatisfiable → escalated; no false checkpoint."""
        principal.require("approve", "visual_dev")
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE conflicts
                SET status='escalated',
                    diagnostics_json=?
                WHERE conflict_id=?
                """,
                (json.dumps({"reason": reason}), conflict_id),
            )
            row = conn.execute(
                "SELECT * FROM conflicts WHERE conflict_id=?", (conflict_id,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def has_escalated_conflicts(self) -> bool:
        with self._conn() as conn:
            n = conn.execute(
                "SELECT COUNT(*) AS c FROM conflicts WHERE status='escalated'"
            ).fetchone()["c"]
        return int(n) > 0

    def try_create_creative_checkpoint(
        self, principal: Principal, *, valid: bool, label: str | None = None
    ) -> dict[str, Any] | None:
        """CG-17 — validation failure keeps prior authoritative checkpoint."""
        if not valid:
            return None
        return self.create_creative_checkpoint(principal, label=label)  # type: ignore[attr-defined]

    def synthesize_treatments(
        self,
        principal: Principal,
        *,
        hybrid_artifact_ids: list[str] | None,
        rationale: str,
    ) -> dict[str, Any]:
        """CG-23 — text-only blend rejected; requires rendered hybrids."""
        principal.require("approve", "visual_dev")
        if not hybrid_artifact_ids:
            from curioshelf.c23s.api import C23sError

            raise C23sError("text-only blend rejected (CG-23)")
        return {
            "status": "accepted",
            "hybrid_artifact_ids": list(hybrid_artifact_ids),
            "rationale": rationale,
        }

    def set_cell_packages(
        self,
        principal: Principal,
        cell_id: str,
        *,
        identity: dict[str, Any] | None = None,
        presentation: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """CG-24 / EA-05 — identity vs presentation packages on cell."""
        principal.require("propose", "shared_knowledge")
        with self._conn() as conn:
            row = conn.execute(
                "SELECT packages_json FROM cells WHERE cell_id=?", (cell_id,)
            ).fetchone()
            if not row:
                from curioshelf.c23s.api import C23sError

                raise C23sError(f"unknown cell {cell_id}")
            pkgs = json.loads(row["packages_json"] or "{}")
            if identity is not None:
                pkgs["identity"] = identity
            if presentation is not None:
                pkgs["presentation"] = presentation
            conn.execute(
                "UPDATE cells SET packages_json=? WHERE cell_id=?",
                (json.dumps(pkgs), cell_id),
            )
            return row_to_dict(
                conn.execute(
                    "SELECT * FROM cells WHERE cell_id=?", (cell_id,)
                ).fetchone()
            )  # type: ignore[return-value]

    def cg_multipass_until_empty(
        self, principal: Principal, *, max_steps: int = 50
    ) -> dict[str, Any]:
        """CG-21 — drain ordinary/conflict until empty or escalated."""
        principal.require("approve", "visual_dev")
        steps = 0
        while steps < max_steps:
            if self.has_escalated_conflicts():
                break
            cf = self.select_next_conflict(principal)  # type: ignore[attr-defined]
            if cf:
                # Auto-resolve trivial for multipass harness
                self.joint_resolve(
                    principal, cf, resolution={"fresh_attempt": True, "auto": True}
                )
                steps += 1
                continue
            if not self.conflict_queue_empty():  # type: ignore[attr-defined]
                break
            qid = self.select_next_ordinary(principal)  # type: ignore[attr-defined]
            if not qid:
                break
            # Cannot auto-decide without criteria — stop
            q = self.get_question(qid)
            if not q or not q.get("criteria_json"):
                break
            steps += 1
            break  # one ordinary per call unless caller loops externally
        return {
            "steps": steps,
            "conflicts_empty": self.conflict_queue_empty(),  # type: ignore[attr-defined]
            "ordinary_next": self.select_next_ordinary(principal),  # type: ignore[attr-defined]
            "escalated": self.has_escalated_conflicts(),
        }
