"""Claim propose / evaluate / approve / supersede (KS-01, KS-02)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from curioshelf.c23s.authz import Principal
from curioshelf.c23s.store import _uid, row_to_dict


class ClaimsMixin:
    """Mixed into C23s."""

    def _conn(self) -> sqlite3.Connection:  # provided by C23s
        raise NotImplementedError

    def propose_claim(
        self,
        principal: Principal,
        *,
        body: str,
        claim_class: str = "creative_hypothesis",
        entity_id: str | None = None,
        evidence: list[dict] | None = None,
    ) -> dict[str, Any]:
        """KS-01 — propose; retained until reject/approve/supersede."""
        principal.require("propose", "shared_knowledge")
        from curioshelf.c23s.api import C23sError

        if claim_class not in (
            "source_fact",
            "source_inference",
            "creative_hypothesis",
            "approved_choice",
        ):
            raise C23sError(f"bad claim_class {claim_class}")
        # VD-02 / EA-02 — source_fact requires evidence anchor
        if claim_class == "source_fact" and not evidence:
            raise C23sError("source_fact requires evidence anchor (VD-02)")
        # XT-06 — reject fake certainty on unclear text
        if claim_class == "source_fact":
            for ev in evidence or []:
                if ev.get("supported") is False or ev.get("status") == "ambiguous":
                    raise C23sError(
                        "unsupported source_fact rejected (XT-06)"
                    )
        cid = _uid("claim")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO claims(
                  claim_id, entity_id, claim_class, body, evidence_json,
                  status, revision, created_by
                ) VALUES (?, ?, ?, ?, ?, 'proposed', 1, ?)
                """,
                (
                    cid,
                    entity_id,
                    claim_class,
                    body,
                    json.dumps(evidence or []),
                    principal.id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM claims WHERE claim_id=?", (cid,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def reject_claim(self, principal: Principal, claim_id: str) -> dict[str, Any]:
        """KS-01 — rejected claims retained (not deleted)."""
        principal.require("approve", "shared_knowledge")
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM claims WHERE claim_id=?", (claim_id,)
            ).fetchone()
            if not row:
                from curioshelf.c23s.api import C23sError

                raise C23sError(f"unknown claim {claim_id}")
            conn.execute(
                "UPDATE claims SET status='rejected' WHERE claim_id=?", (claim_id,)
            )
            row = conn.execute(
                "SELECT * FROM claims WHERE claim_id=?", (claim_id,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def approve_claim(self, principal: Principal, claim_id: str) -> dict[str, Any]:
        """KS-01 — partial approve path (per-claim)."""
        principal.require("approve", "shared_knowledge")
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM claims WHERE claim_id=?", (claim_id,)
            ).fetchone()
            if not row:
                from curioshelf.c23s.api import C23sError

                raise C23sError(f"unknown claim {claim_id}")
            if row["status"] == "rejected":
                from curioshelf.c23s.api import C23sError

                raise C23sError("cannot approve rejected claim")
            conn.execute(
                "UPDATE claims SET status='approved' WHERE claim_id=?", (claim_id,)
            )
            row = conn.execute(
                "SELECT * FROM claims WHERE claim_id=?", (claim_id,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def supersede_claim(
        self,
        principal: Principal,
        *,
        old_claim_id: str,
        body: str,
        claim_class: str | None = None,
    ) -> dict[str, Any]:
        """KS-02 — append superseding claim; old becomes superseded."""
        principal.require("approve", "shared_knowledge")
        with self._conn() as conn:
            old = conn.execute(
                "SELECT * FROM claims WHERE claim_id=?", (old_claim_id,)
            ).fetchone()
            if not old:
                from curioshelf.c23s.api import C23sError

                raise C23sError(f"unknown claim {old_claim_id}")
            new_id = _uid("claim")
            rev = int(old["revision"]) + 1
            conn.execute(
                """
                INSERT INTO claims(
                  claim_id, entity_id, claim_class, body, evidence_json,
                  status, supersedes_id, revision, created_by
                ) VALUES (?, ?, ?, ?, ?, 'approved', ?, ?, ?)
                """,
                (
                    new_id,
                    old["entity_id"],
                    claim_class or old["claim_class"],
                    body,
                    old["evidence_json"],
                    old_claim_id,
                    rev,
                    principal.id,
                ),
            )
            conn.execute(
                "UPDATE claims SET status='superseded' WHERE claim_id=?",
                (old_claim_id,),
            )
            row = conn.execute(
                "SELECT * FROM claims WHERE claim_id=?", (new_id,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def list_claims(
        self, *, status: str | None = None, entity_id: str | None = None
    ) -> list[dict[str, Any]]:
        with self._conn() as conn:
            q = "SELECT * FROM claims WHERE 1=1"
            args: list[Any] = []
            if status:
                q += " AND status=?"
                args.append(status)
            if entity_id:
                q += " AND entity_id=?"
                args.append(entity_id)
            rows = conn.execute(q, args).fetchall()
        return [row_to_dict(r) for r in rows]  # type: ignore[misc]

    def current_claims(self, entity_id: str | None = None) -> list[dict[str, Any]]:
        """KS-02 — projection shows approved only."""
        return self.list_claims(status="approved", entity_id=entity_id)
