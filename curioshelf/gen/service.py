"""Shared gen.comfy / gen.judge / gen.complete with cache, budget, mock (GA-16…18)."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Protocol

from curioshelf.gen.profiles import default_image_model_registry
from curioshelf.gen.raster import ImageModelRegistry, resolve_raster_params
from curioshelf.project_kinds import ProjectKinds

SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*\S+"),
    re.compile(r"sk-[A-Za-z0-9]{8,}"),
    re.compile(r"(?i)Bearer\s+[A-Za-z0-9._\-]+"),
)


class GenService(Protocol):
    def load_templates(self, path: Path) -> dict[str, Any]: ...

    def comfy_health(self, *, backend: str = "mock") -> dict[str, Any]: ...

    def comfy_submit(
        self,
        *,
        template_id: str,
        params: dict[str, Any] | None = None,
        backend: str = "mock",
    ) -> dict[str, Any]: ...

    def judge(
        self,
        *,
        candidates: list[dict[str, Any]],
        criteria: list[str] | dict[str, Any] | None = None,
        backend: str = "mock",
        budget: int | None = None,
    ) -> dict[str, Any]: ...

    def complete(
        self,
        *,
        prompt: str,
        schema: dict[str, Any] | None = None,
        backend: str = "mock",
        role: str = "casual",
        budget: int | None = None,
    ) -> dict[str, Any]: ...

    def resolve_secret(
        self, *, name: str, env_file: str | Path | None = None
    ) -> dict[str, Any]: ...

    def redact(self, text: str) -> str: ...


class DefaultGenService:
    """In-process gen.* with content-hash cache and mock backends.

    Image models are injectable via ``models`` (``ImageModelRegistry``).
    Templates pick a profile with ``profile``; callers pass binding overrides only.
    """

    def __init__(self, models: ImageModelRegistry | None = None) -> None:
        self.templates: dict[str, Any] = {}
        self.models = models or default_image_model_registry()
        self._cache: dict[str, dict[str, Any]] = {}
        self._call_counts: dict[str, int] = {"judge": 0, "complete": 0, "comfy": 0}
        self._budgets: dict[str, int | None] = {
            "judge": None,
            "complete": None,
            "comfy": None,
        }
        self.kinds: ProjectKinds | None = None

    def load_templates(self, path: Path) -> dict[str, Any]:
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        templates = data.get("templates") if isinstance(data, dict) else data
        if not isinstance(templates, dict):
            raise ValueError("gen templates must be a mapping under templates")
        self.templates = {str(k): dict(v) for k, v in templates.items()}
        return {
            "ok": True,
            "count": len(self.templates),
            "template_ids": sorted(self.templates),
            "versioned": True,
        }

    def comfy_health(self, *, backend: str = "mock") -> dict[str, Any]:
        if backend != "mock":
            return {
                "ok": False,
                "error": f"comfy backend {backend!r} not available in-process",
            }
        return {"ok": True, "backend": "mock", "ready": True, "queue_depth": 0}

    def comfy_submit(
        self,
        *,
        template_id: str,
        params: dict[str, Any] | None = None,
        backend: str = "mock",
    ) -> dict[str, Any]:
        budget = self._budgets.get("comfy")
        self._call_counts["comfy"] += 1
        if budget is not None and self._call_counts["comfy"] > budget:
            return {
                "ok": False,
                "error": "budget_exceeded",
                "status": "budget_exceeded",
            }
        tmpl = self.templates.get(template_id)
        if tmpl is None:
            return {"ok": False, "error": f"unknown template {template_id!r}"}
        if backend != "mock":
            return {
                "ok": False,
                "error": f"comfy backend {backend!r} not available in-process",
            }
        params = dict(params or {})
        profile_id = str(
            params.get("profile")
            or tmpl.get("profile")
            or self._infer_profile_id(tmpl)
        )
        try:
            profile = self.models.require(profile_id)
        except KeyError as exc:
            return {"ok": False, "error": str(exc)}

        try:
            raster = resolve_raster_params(
                template=tmpl,
                template_id=template_id,
                profile=profile,
                params=params,
                kinds=self.kinds,
                entity_id=params.get("entity_id"),
                state=params.get("state"),
                run_id=params.get("run_id"),
            )
            graph = profile.build_graph(raster)
        except (KeyError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

        model_filename = profile.model_filename()
        seed = raster.seed
        artifact = {
            "candidate_id": f"{template_id}-{seed}",
            "template_id": template_id,
            "seed": seed,
            "profile": profile.id,
            "model": model_filename,
            "model_filename": Path(model_filename).name,
            "graph_version": tmpl.get("version") or "1",
            "width": raster.width,
            "height": raster.height,
            "mode": raster.mode,
            "prompt": raster.prompt,
            "bytes_sha256": hashlib.sha256(
                f"{template_id}:{seed}:{profile.id}:{raster.prompt}".encode()
            ).hexdigest(),
            "backend": "mock",
            "graph": graph,
            "raster": raster.as_dict(),
        }
        return {
            "ok": True,
            "status": "succeeded",
            "artifact": artifact,
            "model_filename": Path(model_filename).name,
            "profile": profile.id,
            "template_id": template_id,
            "template_version": tmpl.get("version") or "1",
            "graph": graph,
            "raster": raster.as_dict(),
        }

    @staticmethod
    def _infer_profile_id(tmpl: dict[str, Any]) -> str:
        """Back-compat: old templates with ``model: sdxl/...`` map to sdxl-match3."""
        model = str(tmpl.get("model") or "")
        if "qwen" in model.lower() or tmpl.get("graph_family") == "qwen":
            return "qwen-image-2512-lightning"
        if model or tmpl.get("graph"):
            return "sdxl-match3"
        return "qwen-image-2512-lightning"

    def judge(
        self,
        *,
        candidates: list[dict[str, Any]],
        criteria: list[str] | dict[str, Any] | None = None,
        backend: str = "mock",
        budget: int | None = None,
    ) -> dict[str, Any]:
        if budget is not None:
            self._budgets["judge"] = budget
        self._call_counts["judge"] += 1
        if self._budgets.get("judge") is not None and self._call_counts["judge"] > int(
            self._budgets["judge"] or 0
        ):
            return {
                "ok": False,
                "error": "budget_exceeded",
                "status": "budget_exceeded",
            }
        crit_list = self._normalize_criteria(criteria)
        cache_key = self._cache_key(
            "judge",
            {
                "candidates": candidates,
                "criteria": crit_list,
                "backend": backend,
            },
        )
        if cache_key in self._cache:
            hit = dict(self._cache[cache_key])
            hit["cache_hit"] = True
            return hit
        if backend != "mock":
            return {"ok": False, "error": f"judge backend {backend!r} not available"}
        scores: list[dict[str, Any]] = []
        for cand in candidates:
            cid = str(cand.get("candidate_id") or cand.get("id") or "cand")
            seed = int(cand.get("seed") or 0)
            row: dict[str, Any] = {"candidate_id": cid, "scores": {}, "total": 0.0}
            for name in crit_list:
                # Deterministic mock: originality fails closed when explicitly false/missing flag.
                if name == "originality":
                    present = cand.get("originality_checked")
                    if present is False or (
                        present is None and cand.get("skip_originality")
                    ):
                        row["scores"][name] = 0.0
                    else:
                        row["scores"][name] = 0.85 + (seed % 10) / 100.0
                else:
                    row["scores"][name] = 0.7 + ((seed + len(name)) % 20) / 100.0
            row["total"] = round(
                sum(row["scores"].values()) / max(len(row["scores"]), 1), 4
            )
            row["pass"] = all(v >= 0.5 for v in row["scores"].values())
            if "originality" in crit_list and row["scores"].get("originality", 0) < 0.5:
                row["pass"] = False
                row["block_auto_promote"] = True
            scores.append(row)
        scores.sort(key=lambda r: (-float(r["total"]), str(r["candidate_id"])))
        out = {
            "ok": True,
            "backend": "mock",
            "criteria": crit_list,
            "scores": scores,
            "cache_hit": False,
            "cache_key": cache_key,
        }
        self._cache[cache_key] = dict(out)
        return out

    def complete(
        self,
        *,
        prompt: str,
        schema: dict[str, Any] | None = None,
        backend: str = "mock",
        role: str = "casual",
        budget: int | None = None,
    ) -> dict[str, Any]:
        if role == "advisory":
            return {
                "ok": False,
                "error": "advisory role never runs as routine work",
                "role": role,
            }
        if budget is not None:
            self._budgets["complete"] = budget
        self._call_counts["complete"] += 1
        if self._budgets.get("complete") is not None and self._call_counts[
            "complete"
        ] > int(self._budgets["complete"] or 0):
            return {
                "ok": False,
                "error": "budget_exceeded",
                "status": "budget_exceeded",
            }
        cache_key = self._cache_key(
            "complete",
            {
                "prompt": prompt,
                "schema": schema or {},
                "backend": backend,
                "role": role,
            },
        )
        if cache_key in self._cache:
            hit = dict(self._cache[cache_key])
            hit["cache_hit"] = True
            return hit
        if backend != "mock":
            return {"ok": False, "error": f"complete backend {backend!r} not available"}
        text = f"mock:{hashlib.sha256(prompt.encode()).hexdigest()[:12]}"
        payload: dict[str, Any] = {"text": text, "role": role}
        if schema:
            payload["json"] = {k: f"mock-{k}" for k in schema.get("properties", schema)}
        out = {
            "ok": True,
            "backend": "mock",
            "result": payload,
            "cache_hit": False,
            "cache_key": cache_key,
        }
        self._cache[cache_key] = dict(out)
        return out

    def resolve_secret(
        self, *, name: str, env_file: str | Path | None = None
    ) -> dict[str, Any]:
        """Resolve secret from env-file path or process env — never return raw in errors."""
        value = None
        source = None
        if env_file:
            path = Path(env_file)
            if path.is_file():
                for line in path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    if k.strip() == name:
                        value = v.strip().strip('"').strip("'")
                        source = "env_file"
                        break
        if value is None:
            value = os.environ.get(name)
            if value:
                source = "env"
        if not value:
            return {
                "ok": False,
                "error": f"secret {name!r} not found",
                "redacted": True,
            }
        return {
            "ok": True,
            "name": name,
            "source": source,
            "present": True,
            # Never expose the secret value to callers of product verbs.
            "value_redacted": True,
            "fingerprint": hashlib.sha256(value.encode()).hexdigest()[:12],
        }

    def redact(self, text: str) -> str:
        out = text
        for pat in SECRET_PATTERNS:
            out = pat.sub("[REDACTED]", out)
        return out

    @staticmethod
    def _normalize_criteria(criteria: list[str] | dict[str, Any] | None) -> list[str]:
        if criteria is None:
            return ["readable_64px", "transparent_bg", "originality"]
        if isinstance(criteria, dict):
            return [str(k) for k in criteria]
        return [str(c) for c in criteria]

    @staticmethod
    def _cache_key(kind: str, payload: dict[str, Any]) -> str:
        blob = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(f"{kind}:{blob}".encode()).hexdigest()
