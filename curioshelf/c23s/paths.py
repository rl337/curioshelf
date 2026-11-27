"""Filesystem locations for c23s DB and CAS.

Defaults are unset until ``configure(...)`` is called by the host project
(``ProjectProfile`` / application startup). Standalone curioshelf may call
``configure(root=Path.cwd())``.
"""

from __future__ import annotations

from pathlib import Path

_root: Path | None = None
ROOT: Path | None = None
C23S_ROOT: Path | None = None
CAS_ROOT: Path | None = None
DEFAULT_DB: Path | None = None


def configure(
    *,
    root: Path | None = None,
    c23s_root: Path | None = None,
    cas_root: Path | None = None,
) -> None:
    """Override CMS filesystem roots for the active project."""
    global ROOT, C23S_ROOT, CAS_ROOT, DEFAULT_DB, _root
    if root is not None:
        _root = Path(root)
        ROOT = _root
    if c23s_root is not None:
        C23S_ROOT = Path(c23s_root)
    elif root is not None:
        C23S_ROOT = _root / "production" / "c23s"
    if cas_root is not None:
        CAS_ROOT = Path(cas_root)
    elif root is not None:
        CAS_ROOT = _root / "production" / "media" / "cas"
    if C23S_ROOT is not None:
        DEFAULT_DB = C23S_ROOT / "c23s.sqlite"


def _require_root(name: str, value: Path | None) -> Path:
    if value is None:
        raise RuntimeError(
            f"c23s paths.{name} is not configured; call curioshelf.c23s.paths.configure(...)"
        )
    return value


def universe_db(universe_id: str) -> Path:
    """One SQLite repository per universe (design-cms-versioned-core §1)."""
    if not universe_id or "/" in universe_id or universe_id.startswith("."):
        raise ValueError(f"invalid universe id {universe_id!r}")
    root = _require_root("C23S_ROOT", C23S_ROOT)
    return root / "universes" / f"{universe_id}.sqlite"


def ensure_c23s_dir() -> None:
    _require_root("C23S_ROOT", C23S_ROOT).mkdir(parents=True, exist_ok=True)


def ensure_cas_dir() -> None:
    _require_root("CAS_ROOT", CAS_ROOT).mkdir(parents=True, exist_ok=True)


def ensure_dirs() -> None:
    """Create both roots (CLI / default store). Tests should avoid calling this."""
    ensure_c23s_dir()
    ensure_cas_dir()
