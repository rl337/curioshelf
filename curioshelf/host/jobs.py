"""Async job queue for host tools (GA-12, GA-UX-04, GA-14, GA-15)."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from curioshelf.tools.registry import execute


class JobService(Protocol):
    def submit(
        self,
        *,
        tool: str,
        params: dict[str, Any] | None = None,
        project_root: Path | None = None,
        idempotency_key: str | None = None,
        budget: int | None = None,
        worker: str | None = None,
    ) -> dict[str, Any]: ...

    def get(self, job_id: str) -> dict[str, Any] | None: ...

    def list(
        self,
        *,
        project_root: Path | None = None,
        tool: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]: ...

    def cancel(self, job_id: str) -> dict[str, Any]: ...

    def retry(self, job_id: str) -> dict[str, Any]: ...

    def pull(
        self,
        *,
        backends: list[str],
        worker: str,
    ) -> dict[str, Any] | None: ...


@dataclass
class _Job:
    id: str
    tool: str
    params: dict[str, Any]
    status: str
    project_root: str | None = None
    idempotency_key: str | None = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    progress: float = 0.0
    log: list[str] = field(default_factory=list)
    result: dict[str, Any] | None = None
    artifact_ids: list[str] = field(default_factory=list)
    error: str | None = None
    budget: int | None = None
    worker: str | None = None
    backend: str = "mock"
    queued_for_worker: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "job_id": self.id,
            "tool": self.tool,
            "kind": self.tool.split(".", 1)[0] if "." in self.tool else self.tool,
            "params": dict(self.params),
            "status": self.status,
            "project_root": self.project_root,
            "idempotency_key": self.idempotency_key,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "progress": self.progress,
            "log_tail": self.log[-20:],
            "result": self.result,
            "artifact_ids": list(self.artifact_ids),
            "error": self.error,
            "budget": self.budget,
            "worker": self.worker,
            "backend": self.backend,
            "queued_for_worker": self.queued_for_worker,
        }


class DefaultJobService:
    """In-process job store; ``backend=mock`` runs immediately (GA-14)."""

    def __init__(self) -> None:
        self._jobs: dict[str, _Job] = {}
        self._by_idem: dict[str, str] = {}

    def submit(
        self,
        *,
        tool: str,
        params: dict[str, Any] | None = None,
        project_root: Path | None = None,
        idempotency_key: str | None = None,
        budget: int | None = None,
        worker: str | None = None,
    ) -> dict[str, Any]:
        params = dict(params or {})
        backend = str(params.get("backend") or "mock")
        if idempotency_key:
            existing_id = self._by_idem.get(idempotency_key)
            if existing_id and existing_id in self._jobs:
                return {
                    "ok": True,
                    **self._jobs[existing_id].to_dict(),
                    "idempotent": True,
                }
        job_id = f"job-{uuid.uuid4().hex[:12]}"
        job = _Job(
            id=job_id,
            tool=tool,
            params=params,
            status="queued",
            project_root=str(project_root) if project_root else None,
            idempotency_key=idempotency_key,
            budget=budget,
            backend=backend,
            queued_for_worker=bool(worker) or backend not in {"mock", "live"},
            worker=worker,
        )
        self._jobs[job_id] = job
        if idempotency_key:
            self._by_idem[idempotency_key] = job_id
        if budget is not None and budget <= 0:
            job.status = "budget_exceeded"
            job.error = "budget_exceeded"
            job.updated_at = time.time()
            job.log.append("budget_exceeded")
            return {"ok": True, **job.to_dict()}
        if job.queued_for_worker:
            job.status = "queued"
            job.log.append(f"waiting for worker backends={backend}")
            return {"ok": True, **job.to_dict()}
        return self._run(job)

    def _run(self, job: _Job) -> dict[str, Any]:
        job.status = "running"
        job.progress = 0.1
        job.updated_at = time.time()
        job.log.append(f"start {job.tool}")
        # Redact any accidental token fields from params before execute/log.
        safe_params = {
            k: ("***" if "token" in k.lower() or "secret" in k.lower() else v)
            for k, v in job.params.items()
        }
        result = execute(job.tool, {**job.params, "backend": job.backend})
        job.progress = 1.0
        job.updated_at = time.time()
        data = result.data if isinstance(result.data, dict) else {"data": result.data}
        # Never echo tokens into job records.
        blob = json.dumps(data, default=str)
        if "token" in blob.lower() and any(
            isinstance(v, str) and len(v) > 8
            for k, v in job.params.items()
            if "token" in k.lower()
        ):
            data = {k: v for k, v in data.items() if "token" not in k.lower()}
        job.result = data
        job.artifact_ids = list(data.get("artifact_ids") or [])
        if result.code != 0:
            job.status = "failed"
            err = result.stderr
            if isinstance(err, list):
                job.error = err[0] if err else "tool failed"
            else:
                job.error = str(err or "tool failed")
            job.log.append(f"failed: {job.error}")
        else:
            job.status = "succeeded"
            job.log.append("succeeded")
        # Drop secrets from stored params
        job.params = safe_params
        return {"ok": True, **job.to_dict()}

    def get(self, job_id: str) -> dict[str, Any] | None:
        job = self._jobs.get(job_id)
        return job.to_dict() if job else None

    def list(
        self,
        *,
        project_root: Path | None = None,
        tool: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = []
        root = str(project_root) if project_root else None
        for job in self._jobs.values():
            if root and job.project_root != root:
                continue
            if tool and job.tool != tool:
                continue
            if status and job.status != status:
                continue
            rows.append(job.to_dict())
        rows.sort(key=lambda r: r["created_at"], reverse=True)
        return rows

    def cancel(self, job_id: str) -> dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None:
            return {"ok": False, "error": f"unknown job {job_id}"}
        if job.status in {"succeeded", "failed", "cancelled", "budget_exceeded"}:
            return {
                "ok": False,
                "error": f"job {job_id} already {job.status}",
                **job.to_dict(),
            }
        job.status = "cancelled"
        job.updated_at = time.time()
        job.log.append("cancelled")
        return {"ok": True, **job.to_dict()}

    def retry(self, job_id: str) -> dict[str, Any]:
        job = self._jobs.get(job_id)
        if job is None:
            return {"ok": False, "error": f"unknown job {job_id}"}
        new_params = {
            k: v
            for k, v in job.params.items()
            if "token" not in k.lower() and "secret" not in k.lower()
        }
        return self.submit(
            tool=job.tool,
            params=new_params,
            project_root=Path(job.project_root) if job.project_root else None,
            budget=job.budget,
        )

    def pull(
        self,
        *,
        backends: list[str],
        worker: str,
    ) -> dict[str, Any] | None:
        """Worker pull: claim a queued job matching advertised backends (GA-15)."""
        for job in self._jobs.values():
            if job.status != "queued" or not job.queued_for_worker:
                continue
            if job.backend not in backends and "any" not in backends:
                continue
            # Payload must not embed secrets — worker resolves locally.
            payload = job.to_dict()
            payload["params"] = {
                k: v
                for k, v in payload["params"].items()
                if "token" not in k.lower()
                and "secret" not in k.lower()
                and "api_key" not in k.lower()
            }
            job.status = "running"
            job.worker = worker
            job.updated_at = time.time()
            job.log.append(f"pulled by {worker}")
            # Execute locally as the worker would (mock path).
            return self._run(job)
        return None


def idempotency_digest(*, tool: str, params: dict[str, Any]) -> str:
    blob = json.dumps({"tool": tool, "params": params}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()
