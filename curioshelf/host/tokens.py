"""Project-scoped API tokens for ci / agent (GA-13)."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class TokenService(Protocol):
    def issue(
        self,
        *,
        project_root: Path,
        principal: str,
        scopes: list[str] | None = None,
    ) -> dict[str, Any]: ...

    def authenticate(
        self,
        *,
        project_root: Path,
        token: str | None = None,
        token_file: str | Path | None = None,
        token_env: str | None = None,
    ) -> dict[str, Any]: ...

    def redact(self, text: str) -> str: ...


@dataclass
class DefaultTokenService:
    """Tokens from env/file only — never argv in product docs; redact from logs."""

    _known: set[str] = field(default_factory=set)
    _by_project: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)

    def issue(
        self,
        *,
        project_root: Path,
        principal: str,
        scopes: list[str] | None = None,
    ) -> dict[str, Any]:
        if principal not in {"ci", "agent"}:
            return {
                "ok": False,
                "error": f"principal {principal!r} not allowed for API tokens (ci|agent)",
            }
        project_root = Path(project_root)
        raw = f"cs_{principal}_{secrets.token_urlsafe(24)}"
        digest = hashlib.sha256(raw.encode()).hexdigest()
        record = {
            "principal": principal,
            "scopes": list(scopes or ["project", "jobs", "tools", "export"]),
            "digest": digest,
            "created_at": time.time(),
            "project": str(project_root),
        }
        store = self._load(project_root)
        store[digest] = {k: v for k, v in record.items() if k != "digest"}
        store[digest]["digest"] = digest
        self._save(project_root, store)
        self._known.add(raw)
        # Return token once; callers must place it in env/file — never log it.
        return {
            "ok": True,
            "principal": principal,
            "scopes": record["scopes"],
            "token": raw,
            "token_file_hint": str(project_root / "config" / "api_token"),
            "digest": digest,
        }

    def authenticate(
        self,
        *,
        project_root: Path,
        token: str | None = None,
        token_file: str | Path | None = None,
        token_env: str | None = None,
    ) -> dict[str, Any]:
        """Resolve token from file or env value — product path never takes argv token in CLI.

        Studio verb may accept ``token_file`` / ``token_env`` only; raw ``token`` is
        allowed for in-process harness when already loaded from file.
        """
        project_root = Path(project_root)
        raw = None
        source = None
        if token_file:
            path = Path(token_file)
            if not path.is_file():
                return {"ok": False, "error": f"token file missing: {path}"}
            raw = path.read_text(encoding="utf-8").strip()
            source = "file"
        elif token_env:
            import os

            raw = os.environ.get(token_env)
            if not raw:
                return {"ok": False, "error": f"env {token_env} empty"}
            source = "env"
        elif token:
            raw = token
            source = "memory"
        else:
            # Default file location
            path = project_root / "config" / "api_token"
            if path.is_file():
                raw = path.read_text(encoding="utf-8").strip()
                source = "file"
        if not raw:
            return {"ok": False, "error": "no token from env/file"}
        digest = hashlib.sha256(raw.encode()).hexdigest()
        store = self._load(project_root)
        rec = store.get(digest)
        if rec is None:
            # tokens issued by another process (``issue-token``) since this one cached the file
            self._by_project.pop(str(project_root.resolve()), None)
            rec = self._load(project_root).get(digest)
        if rec is None:
            return {"ok": False, "error": "invalid token"}
        self._known.add(raw)
        return {
            "ok": True,
            "principal": rec["principal"],
            "scopes": list(rec.get("scopes") or []),
            "source": source,
            "digest": digest,
        }

    def has_tokens(self, project_root: Path) -> bool:
        """True when at least one token has been issued for the project (re-reads the file)."""
        self._by_project.pop(str(Path(project_root).resolve()), None)
        return bool(self._load(Path(project_root)))

    def redact(self, text: str) -> str:
        out = text
        for tok in self._known:
            if tok and tok in out:
                out = out.replace(tok, "***")
        return out

    def write_token_file(self, project_root: Path, token: str) -> Path:
        path = Path(project_root) / "config" / "api_token"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token.strip() + "\n", encoding="utf-8")
        self._known.add(token.strip())
        return path

    def _load(self, project_root: Path) -> dict[str, dict[str, Any]]:
        key = str(Path(project_root).resolve())
        if key in self._by_project:
            return self._by_project[key]
        path = Path(project_root) / "config" / "api_tokens.json"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            store = dict(data.get("tokens") or {})
        else:
            store = {}
        self._by_project[key] = store
        return store

    def _save(self, project_root: Path, store: dict[str, dict[str, Any]]) -> None:
        key = str(Path(project_root).resolve())
        self._by_project[key] = store
        path = Path(project_root) / "config" / "api_tokens.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"tokens": store}, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
