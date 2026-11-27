"""Editorial checkpoints (KS-CP-*). Distinct from creative CP and release tags."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from curioshelf.c23s.authz import Principal
from curioshelf.c23s.store import _uid, row_to_dict


class EditorialMixin:
    """Mixed into C23s."""

    def _conn(self) -> sqlite3.Connection:
        raise NotImplementedError

    def get_release(self, tag: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def create_editorial_checkpoint(
        self,
        principal: Principal,
        *,
        bible_ref: str,
        payload: dict[str, Any] | None = None,
        label: str | None = None,
        parent_id: str | None = None,
        lineage_id: str | None = None,
    ) -> dict[str, Any]:
        """KS-CP-01 / KS-CP-06 — atomic editorial unit; embeds bible_ref."""
        if not (
            principal.can("propose", "comic")
            or principal.can("propose", "animation")
            or principal.can("propose", "platform")
        ):
            from curioshelf.c23s.authz import AuthzError

            raise AuthzError(f"{principal.id} cannot create editorial checkpoint")
        if self.get_release(bible_ref) is None:
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"unknown bible_ref tag: {bible_ref}")
        with self._conn() as conn:
            if conn.execute(
                "SELECT 1 FROM invalidated_bible_refs WHERE tag=?", (bible_ref,)
            ).fetchone():
                from curioshelf.c23s.api import C23sError

                raise C23sError(
                    f"stale bible_ref {bible_ref!r} after CG rewind (KS-CP-07)"
                )
            cid = _uid("ecp")
            lin = lineage_id or (parent_id and self._lineage_of(conn, parent_id)) or _uid(
                "line"
            )
            # Only one authoritative head per lineage
            conn.execute(
                "UPDATE editorial_checkpoints SET authoritative=0 WHERE lineage_id=?",
                (lin,),
            )
            conn.execute(
                """
                INSERT INTO editorial_checkpoints(
                  checkpoint_id, parent_id, lineage_id, bible_ref, label,
                  payload_json, authoritative, created_by
                ) VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    cid,
                    parent_id,
                    lin,
                    bible_ref,
                    label,
                    json.dumps(payload or {}),
                    principal.id,
                ),
            )
            row = conn.execute(
                "SELECT * FROM editorial_checkpoints WHERE checkpoint_id=?", (cid,)
            ).fetchone()
        return row_to_dict(row)  # type: ignore[return-value]

    def _lineage_of(self, conn: sqlite3.Connection, checkpoint_id: str) -> str | None:
        row = conn.execute(
            "SELECT lineage_id FROM editorial_checkpoints WHERE checkpoint_id=?",
            (checkpoint_id,),
        ).fetchone()
        return row["lineage_id"] if row else None

    def get_editorial_checkpoint(self, checkpoint_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            return row_to_dict(
                conn.execute(
                    "SELECT * FROM editorial_checkpoints WHERE checkpoint_id=?",
                    (checkpoint_id,),
                ).fetchone()
            )

    def continue_editorial(
        self, principal: Principal, checkpoint_id: str
    ) -> dict[str, Any]:
        """KS-CP-02 / KS-CP-10 — restore head; idempotent if already head."""
        cp = self.get_editorial_checkpoint(checkpoint_id)
        if not cp:
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"unknown editorial checkpoint {checkpoint_id}")
        # Stale pin check
        with self._conn() as conn:
            if conn.execute(
                "SELECT 1 FROM invalidated_bible_refs WHERE tag=?", (cp["bible_ref"],)
            ).fetchone():
                from curioshelf.c23s.api import C23sError

                raise C23sError(
                    f"stale bible_ref {cp['bible_ref']!r} after CG rewind (KS-CP-07)"
                )
            if cp["authoritative"]:
                return cp  # KS-CP-10 idempotent
            conn.execute(
                "UPDATE editorial_checkpoints SET authoritative=0 WHERE lineage_id=?",
                (cp["lineage_id"],),
            )
            conn.execute(
                "UPDATE editorial_checkpoints SET authoritative=1 WHERE checkpoint_id=?",
                (checkpoint_id,),
            )
        return self.get_editorial_checkpoint(checkpoint_id)  # type: ignore[return-value]

    def rewind_editorial(
        self, principal: Principal, checkpoint_id: str
    ) -> dict[str, Any]:
        """KS-CP-03 — later checkpoints on lineage become non-authoritative."""
        if not (
            principal.can("approve", "comic")
            or principal.can("propose", "platform")
            or principal.can("approve", "shared_knowledge")
        ):
            from curioshelf.c23s.authz import AuthzError

            raise AuthzError(f"{principal.id} cannot rewind editorial")
        cp = self.get_editorial_checkpoint(checkpoint_id)
        if not cp:
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"unknown editorial checkpoint {checkpoint_id}")
        with self._conn() as conn:
            # De-authoritative all on lineage, then authoritize target
            conn.execute(
                "UPDATE editorial_checkpoints SET authoritative=0 WHERE lineage_id=?",
                (cp["lineage_id"],),
            )
            conn.execute(
                "UPDATE editorial_checkpoints SET authoritative=1 WHERE checkpoint_id=?",
                (checkpoint_id,),
            )
            # Mark descendants (created after target with this as ancestor chain)
            # Simple model: any later rowid on same lineage that isn't the target
            # stays authoritative=0 (already).
        return self.get_editorial_checkpoint(checkpoint_id)  # type: ignore[return-value]

    def redo_editorial_branch(
        self, principal: Principal, from_checkpoint_id: str
    ) -> dict[str, Any]:
        """KS-CP-04 — parallel lineage from a checkpoint."""
        parent = self.get_editorial_checkpoint(from_checkpoint_id)
        if not parent:
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"unknown editorial checkpoint {from_checkpoint_id}")
        return self.create_editorial_checkpoint(
            principal,
            bible_ref=parent["bible_ref"],
            payload=json.loads(parent["payload_json"] or "{}"),
            label=f"redo-from-{from_checkpoint_id}",
            parent_id=from_checkpoint_id,
            lineage_id=_uid("line"),  # new parallel line
        )

    def bookmark_checkpoint(
        self,
        principal: Principal,
        *,
        alias: str,
        checkpoint_id: str,
        kind: str = "editorial",
    ) -> dict[str, str]:
        """KS-CP-05 — named alias without creating a release tag."""
        if not (
            principal.can("propose", "platform")
            or principal.can("propose", "comic")
            or principal.can("propose", "animation")
        ):
            from curioshelf.c23s.authz import AuthzError

            raise AuthzError(f"{principal.id} cannot bookmark checkpoint")
        if kind == "editorial" and not self.get_editorial_checkpoint(checkpoint_id):
            from curioshelf.c23s.api import C23sError

            raise C23sError(f"unknown checkpoint {checkpoint_id}")
        if alias.startswith("bible/") or alias.startswith("issue/"):
            from curioshelf.c23s.api import C23sError

            raise C23sError("bookmark alias must not look like a release tag")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO checkpoint_bookmarks(alias, checkpoint_kind, checkpoint_id)
                VALUES (?, ?, ?)
                ON CONFLICT(alias) DO UPDATE SET
                  checkpoint_kind=excluded.checkpoint_kind,
                  checkpoint_id=excluded.checkpoint_id
                """,
                (alias, kind, checkpoint_id),
            )
        return {"alias": alias, "checkpoint_id": checkpoint_id, "kind": kind}

    def resolve_bookmark(self, alias: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM checkpoint_bookmarks WHERE alias=?", (alias,)
            ).fetchone()
        return row_to_dict(row)

    def invalidate_bible_ref(self, principal: Principal, tag: str, *, reason: str) -> None:
        """Mark bible pin stale after CG rewind (KS-CP-07)."""
        principal.require("approve", "shared_knowledge")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO invalidated_bible_refs(tag, reason) VALUES (?, ?)
                ON CONFLICT(tag) DO UPDATE SET reason=excluded.reason
                """,
                (tag, reason),
            )

    def try_create_editorial_validated(
        self,
        principal: Principal,
        *,
        bible_ref: str,
        payload: dict[str, Any],
        valid: bool,
        parent_id: str | None = None,
    ) -> dict[str, Any] | None:
        """KS-CP-08 — validation failure does not advance head."""
        if not valid:
            return None
        return self.create_editorial_checkpoint(
            principal,
            bible_ref=bible_ref,
            payload=payload,
            parent_id=parent_id,
        )
