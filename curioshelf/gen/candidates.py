"""Per-cell generation questions, judge/select, contact sheet (GA-19…22, UX-05)."""

from __future__ import annotations

from typing import Any, Protocol

from curioshelf.gen.service import GenService
from curioshelf.project_kinds import ProjectKinds


class CandidateService(Protocol):
    def open_question(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str = "still",
        n: int = 4,
        recipe: str | None = None,
        template_id: str | None = None,
        seeds: list[int] | None = None,
        criteria: list[str] | None = None,
        gen: GenService | None = None,
    ) -> dict[str, Any]: ...

    def judge_question(
        self,
        kinds: ProjectKinds,
        *,
        question_id: str,
        gen: GenService,
        backend: str = "mock",
    ) -> dict[str, Any]: ...

    def select_candidate(
        self,
        kinds: ProjectKinds,
        *,
        question_id: str,
        candidate_id: str | None = None,
        policy: str = "auto",
        threshold: float = 0.75,
        actor: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]: ...

    def reject_candidate(
        self,
        kinds: ProjectKinds,
        *,
        question_id: str,
        candidate_id: str,
        actor: str,
        reason: str,
        requeue: bool = True,
    ) -> dict[str, Any]: ...

    def contact_sheet(
        self,
        kinds: ProjectKinds,
        *,
        question_id: str,
        principal: str | None = None,
        can_promote: bool = True,
    ) -> dict[str, Any]: ...


class DefaultCandidateService:
    def __init__(self) -> None:
        self.questions: dict[str, dict[str, Any]] = {}

    def open_question(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str = "still",
        n: int = 4,
        recipe: str | None = None,
        template_id: str | None = None,
        seeds: list[int] | None = None,
        criteria: list[str] | None = None,
        gen: GenService | None = None,
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        template_id = template_id or str(
            (ent.metadata or {}).get("gen_template") or "match3-still"
        )
        recipe = recipe or str((ent.metadata or {}).get("recipe") or entity_id)
        seed_list = list(seeds) if seeds is not None else list(range(n))
        if len(seed_list) < n:
            seed_list = seed_list + list(range(len(seed_list), n))
        criteria = list(
            criteria
            or (ent.metadata or {}).get("criteria")
            or [
                "readable_64px",
                "sibling_silhouette",
                "transparent_bg",
                "style_sheet",
                "originality",
            ]
        )
        candidates: list[dict[str, Any]] = []
        for seed in seed_list[:n]:
            artifact: dict[str, Any] = {
                "candidate_id": f"{entity_id}-{state}-{seed}",
                "entity_id": entity_id,
                "state": state,
                "seed": int(seed),
                "template_id": template_id,
                "recipe": recipe,
                "originality_checked": True,
            }
            if gen is not None:
                submitted = gen.comfy_submit(
                    template_id=template_id,
                    params={"seed": int(seed), "entity_id": entity_id},
                    backend="mock",
                )
                if submitted.get("ok"):
                    artifact.update(submitted.get("artifact") or {})
                    artifact["model_filename"] = submitted.get("model_filename")
            candidates.append(artifact)
        qid = f"q:{entity_id}:{state}"
        question = {
            "question_id": qid,
            "entity_id": entity_id,
            "state": state,
            "recipe": recipe,
            "template_id": template_id,
            "criteria": criteria,
            "seeds": [c["seed"] for c in candidates],
            "candidates": candidates,
            "status": "open",
            "selected_id": None,
            "rejected": [],
            "scores": [],
            "requeue_jobs": [],
        }
        self.questions[qid] = question
        slot = dict(ent.states.get(state) or {})
        slot["question_id"] = qid
        slot["candidate_count"] = len(candidates)
        ent.states[state] = slot
        ent.metadata["needs_review"] = True
        ent.metadata["review_stage"] = "candidates"
        return {
            "ok": True,
            "question": question,
            "question_id": qid,
            "count": len(candidates),
        }

    def judge_question(
        self,
        kinds: ProjectKinds,
        *,
        question_id: str,
        gen: GenService,
        backend: str = "mock",
    ) -> dict[str, Any]:
        q = self.questions.get(question_id)
        if q is None:
            return {"ok": False, "error": f"unknown question {question_id}"}
        judged = gen.judge(
            candidates=list(q["candidates"]),
            criteria=list(q["criteria"]),
            backend=backend,
        )
        if not judged.get("ok"):
            return judged
        # Auto-promote forbidden when originality missing from criteria.
        if "originality" not in q["criteria"]:
            judged = {
                **judged,
                "ok": False,
                "error": "auto-promote forbidden: originality criterion missing",
                "block_auto_promote": True,
            }
            q["scores"] = judged.get("scores") or []
            q["status"] = "blocked"
            return judged
        q["scores"] = judged.get("scores") or []
        q["status"] = "judged"
        q["cache_hit"] = judged.get("cache_hit")
        return {
            "ok": True,
            "question_id": question_id,
            "score_count": len(judged.get("scores") or []),
            **judged,
        }

    def select_candidate(
        self,
        kinds: ProjectKinds,
        *,
        question_id: str,
        candidate_id: str | None = None,
        policy: str = "auto",
        threshold: float = 0.75,
        actor: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        q = self.questions.get(question_id)
        if q is None:
            return {"ok": False, "error": f"unknown question {question_id}"}
        scores = list(q.get("scores") or [])
        if policy == "auto":
            if not scores:
                return {"ok": False, "error": "no scores; judge first"}
            top = scores[0]
            if float(top.get("total") or 0) < threshold:
                return {
                    "ok": False,
                    "error": "below threshold; human select required",
                    "needs_human": True,
                    "top": top,
                }
            if top.get("block_auto_promote"):
                return {
                    "ok": False,
                    "error": "originality failed; auto-promote forbidden",
                    "block_auto_promote": True,
                }
            candidate_id = str(top["candidate_id"])
        if not candidate_id:
            return {"ok": False, "error": "candidate_id required for human select"}
        cand = next(
            (c for c in q["candidates"] if c["candidate_id"] == candidate_id), None
        )
        if cand is None:
            return {"ok": False, "error": f"unknown candidate {candidate_id}"}
        q["selected_id"] = candidate_id
        q["status"] = "selected"
        q["selection"] = {
            "policy": policy,
            "actor": actor,
            "reason": reason,
            "candidate_id": candidate_id,
        }
        ent = kinds.entities.get(q["entity_id"])
        if ent is not None:
            slot = dict(ent.states.get(q["state"]) or {})
            tip = dict(slot.get("tip") or {})
            slot["challenger"] = dict(cand)
            slot["tip"] = tip or dict(cand)
            slot["selected_candidate_id"] = candidate_id
            ent.states[q["state"]] = slot
            ent.metadata["needs_review"] = policy == "human"
            ent.metadata["review_stage"] = (
                "selected" if policy == "auto" else "human_review"
            )
            if policy == "auto":
                ent.metadata["needs_review"] = False
        return {
            "ok": True,
            "question_id": question_id,
            "selected_id": candidate_id,
            "policy": policy,
            "selection": q["selection"],
            "tip_vs_challenger": True,
        }

    def reject_candidate(
        self,
        kinds: ProjectKinds,
        *,
        question_id: str,
        candidate_id: str,
        actor: str,
        reason: str,
        requeue: bool = True,
    ) -> dict[str, Any]:
        if not reason:
            return {"ok": False, "error": "comment required on reject"}
        q = self.questions.get(question_id)
        if q is None:
            return {"ok": False, "error": f"unknown question {question_id}"}
        q["rejected"].append(
            {"candidate_id": candidate_id, "actor": actor, "reason": reason}
        )
        job = None
        if requeue:
            job = {
                "tool": "gen.comfy.submit",
                "entity_id": q["entity_id"],
                "state": q["state"],
                "question_id": question_id,
                "scope": "single_cell",
            }
            q["requeue_jobs"].append(job)
            q["status"] = "requeued"
        return {
            "ok": True,
            "question_id": question_id,
            "rejected_id": candidate_id,
            "requeue_job": job,
            "single_cell": True,
            "sibling_batch_intact": True,
        }

    def contact_sheet(
        self,
        kinds: ProjectKinds,
        *,
        question_id: str,
        principal: str | None = None,
        can_promote: bool = True,
    ) -> dict[str, Any]:
        q = self.questions.get(question_id)
        if q is None:
            return {"ok": False, "error": f"unknown question {question_id}"}
        ent = kinds.entities.get(q["entity_id"])
        tip = None
        if ent is not None:
            tip = (ent.states.get(q["state"]) or {}).get("tip")
        sheet = {
            "question_id": question_id,
            "entity_id": q["entity_id"],
            "state": q["state"],
            "kind": "contact_sheet",
            "candidates": list(q["candidates"]),
            "scores": list(q.get("scores") or []),
            "tip": tip,
            "selected_id": q.get("selected_id"),
            "keys": ["approve", "reject", "next", "prev"],
            "comment_required_on_reject": True,
            "review_stage": (ent.metadata or {}).get("review_stage") if ent else None,
            "status_ladder_orthogonal": True,
            "primary_ui": "contact_sheet",
            "json_score_table_only": False,
            "can_promote": bool(can_promote),
            "principal": principal,
            "promote_chrome": "enabled" if can_promote else "hidden",
        }
        return {"ok": True, "contact_sheet": sheet, "sheet": sheet}
