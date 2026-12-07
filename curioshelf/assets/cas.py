"""Content-addressed blob store for imported game assets (GA-06)."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any, Protocol


class ContentAddressedStore(Protocol):
    def put(self, data: bytes, *, meta: dict[str, Any] | None = None) -> str:
        """Store bytes; return sha256 hex digest. Idempotent for same bytes."""
        ...

    def has(self, digest: str) -> bool: ...

    def get(self, digest: str) -> bytes | None: ...

    def meta(self, digest: str) -> dict[str, Any] | None: ...


class FilesystemCas:
    """Project ``media/cas`` store: ``ab/cd/<sha256>`` + sibling ``.meta.json``."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root else None

    def bind(self, project_root: Path) -> FilesystemCas:
        cas = FilesystemCas(Path(project_root) / "media" / "cas")
        cas.root.mkdir(parents=True, exist_ok=True)
        return cas

    def _path(self, digest: str) -> Path:
        assert self.root is not None
        return self.root / digest[:2] / digest[2:4] / digest

    def put(self, data: bytes, *, meta: dict[str, Any] | None = None) -> str:
        digest = hashlib.sha256(data).hexdigest()
        path = self._path(digest)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file():
            # write beside the target, then rename: a reader (or a crash) never sees half a blob
            tmp = path.with_name(
                f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
            )
            tmp.write_bytes(data)
            os.replace(tmp, path)
        if meta:
            meta_path = path.with_suffix(path.suffix + ".meta.json")
            existing = {}
            if meta_path.is_file():
                existing = json.loads(meta_path.read_text(encoding="utf-8"))
            existing.update(meta)
            existing["sha256"] = digest
            meta_path.write_text(
                json.dumps(existing, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        return digest

    def has(self, digest: str) -> bool:
        return self._path(digest).is_file()

    def get(self, digest: str) -> bytes | None:
        path = self._path(digest)
        return path.read_bytes() if path.is_file() else None

    def meta(self, digest: str) -> dict[str, Any] | None:
        path = self._path(digest).with_suffix(self._path(digest).suffix + ".meta.json")
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
