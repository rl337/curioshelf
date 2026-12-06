"""Data contracts + verify + promote gate (GA-23, GA-24)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

from curioshelf.project_kinds import ProjectKinds


class ContractService(Protocol):
    def load(self, path: Path) -> dict[str, Any]: ...

    def verify(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str | None = None,
        contract_id: str | None = None,
    ) -> dict[str, Any]: ...

    def promote(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        to_status: str,
        require_verify: bool = True,
    ) -> dict[str, Any]: ...


class DefaultContractService:
    def __init__(self) -> None:
        self.contracts: dict[str, dict[str, Any]] = {}
        self.evidence: dict[str, dict[str, Any]] = {}

    def load(self, path: Path) -> dict[str, Any]:
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        contracts = data.get("contracts") if isinstance(data, dict) else data
        if isinstance(contracts, list):
            self.contracts = {str(c["id"]): dict(c) for c in contracts}
        else:
            self.contracts = {str(k): dict(v) for k, v in dict(contracts).items()}
        return {
            "ok": True,
            "count": len(self.contracts),
            "contract_ids": sorted(self.contracts),
        }

    def verify(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str | None = None,
        contract_id: str | None = None,
    ) -> dict[str, Any]:
        failures: list[dict[str, Any]] = []
        checked: list[str] = []
        entities = (
            [kinds.entities[entity_id]] if entity_id else list(kinds.entities.values())
        )
        contract_ids = [contract_id] if contract_id else sorted(self.contracts)
        for ent in entities:
            if ent.id not in kinds.entities and entity_id:
                return {
                    "ok": False,
                    "error": f"unknown entity {entity_id}",
                    "exit_code": 1,
                }
            for cid in contract_ids:
                contract = self.contracts.get(cid or "")
                if contract is None:
                    continue
                applies = contract.get("kinds") or contract.get("applies_to")
                if applies and ent.kind not in applies:
                    continue
                checked.append(f"{ent.id}:{cid}")
                for rule in contract.get("rules") or []:
                    rule_id = str(
                        rule.get("id") or rule.get("rule_id") or "asset.unknown"
                    )
                    fail = self._check_rule(ent, rule)
                    if fail:
                        failures.append(
                            {
                                "entity_id": ent.id,
                                "contract_id": cid,
                                "rule_id": rule_id,
                                "message": fail,
                            }
                        )
        passed = not failures
        evidence = {
            "passed": passed,
            "failures": failures,
            "checked": checked,
            "exit_code": 0 if passed else 1,
        }
        if entity_id:
            self.evidence[entity_id] = evidence
            ent = kinds.entities.get(entity_id)
            if ent is not None:
                ent.metadata["verify_evidence"] = evidence
        out: dict[str, Any] = {"ok": passed, **evidence}
        if not passed and failures:
            out["error"] = failures[0].get("message") or failures[0].get("rule_id")
            out["rule_id"] = failures[0].get("rule_id")
        return out

    def promote(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        to_status: str,
        require_verify: bool = True,
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        ladder = list(kinds.status_ladder)
        if to_status not in ladder:
            return {"ok": False, "error": f"unknown status {to_status}"}
        # Gate rendered/final on verify evidence.
        gate_statuses = (
            set(ladder[ladder.index("rendered") :])
            if "rendered" in ladder
            else {"rendered", "final"}
        )
        if require_verify and to_status in gate_statuses:
            evidence = ent.metadata.get("verify_evidence") or self.evidence.get(
                entity_id
            )
            if not evidence or not evidence.get("passed"):
                return {
                    "ok": False,
                    "error": "promote blocked: missing passing verify evidence",
                    "blocked": True,
                    "entity_id": entity_id,
                    "to_status": to_status,
                }
        prev = ent.status
        ent.status = to_status
        commit_meta = {
            "entity_id": entity_id,
            "from_status": prev,
            "to_status": to_status,
            "verify_evidence": ent.metadata.get("verify_evidence"),
        }
        ent.metadata["last_promote"] = commit_meta
        return {
            "ok": True,
            "entity_id": entity_id,
            "status": to_status,
            "commit": commit_meta,
            "evidence_on_commit": True,
        }

    @staticmethod
    def _check_rule(ent: Any, rule: dict[str, Any]) -> str | None:
        rule_id = str(rule.get("id") or "")
        state = str(rule.get("state") or "still")
        slot = ent.states.get(state) or {}
        measurement = slot.get("measurement") or {}
        if rule_id == "asset.lods" or rule.get("type") == "max_triangles":
            max_tri = int(rule.get("max") or rule.get("max_triangles") or 0)
            tris = measurement.get("triangles") or slot.get("triangles")
            if tris is not None and max_tri and int(tris) > max_tri:
                return f"LOD triangles {tris} exceed max {max_tri}"
            # Also check metadata lods list
            lods = (ent.metadata or {}).get("lods") or slot.get("lods") or []
            for lod in lods:
                t = lod.get("triangles") if isinstance(lod, dict) else None
                if t is not None and max_tri and int(t) > max_tri:
                    return f"LOD triangles {t} exceed max {max_tri}"
        if rule_id == "asset.sprite_size" or rule.get("type") == "pixel_size":
            expected = rule.get("size") or rule.get("pixel_size") or [64, 64]
            size = measurement.get("pixel_size") or slot.get("pixel_size")
            if size and list(size) != list(expected):
                return f"pixel size {size} != {expected}"
        if (rule_id == "asset.alpha" or rule.get("type") == "require_alpha") and (
            measurement and not measurement.get("alpha", True)
        ):
            return "alpha channel required"
        return None
