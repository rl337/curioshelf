"""Content-addressed blob store (ADR 002; KS-03)."""

from __future__ import annotations

import hashlib
from pathlib import Path

from curioshelf.c23s import paths as c23s_paths


def _cas_root() -> Path:
    return c23s_paths._require_root("CAS_ROOT", c23s_paths.CAS_ROOT)


def put_bytes(data: bytes) -> str:
    """Store bytes; return sha256 hex digest. Dedupes identical content."""
    c23s_paths.ensure_cas_dir()
    digest = hashlib.sha256(data).hexdigest()
    path = _cas_root() / digest
    if not path.is_file():
        path.write_bytes(data)
    return digest


def get_bytes(digest: str) -> bytes:
    path = _cas_root() / digest
    if not path.is_file():
        raise FileNotFoundError(f"CAS miss: {digest}")
    return path.read_bytes()


def exists(digest: str) -> bool:
    return (_cas_root() / digest).is_file()


def cas_path(digest: str) -> Path:
    return _cas_root() / digest
