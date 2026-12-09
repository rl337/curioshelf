"""ProjectKinds persistence — injectable store (DI-first)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from curioshelf.project_kinds import (
    ProjectKinds,
    read_project_kinds,
    write_project_kinds,
)


class ProjectKindsStore(Protocol):
    """Load/save project kinds for a project root."""

    def load(self, project_root: Path) -> ProjectKinds: ...

    def save(self, project_root: Path, kinds: ProjectKinds) -> None: ...


class FilesystemProjectKindsStore:
    """Default production store: the project's sqlite universe (see kinds/sqlite_store.py)."""

    def load(self, project_root: Path) -> ProjectKinds:
        return read_project_kinds(Path(project_root))

    def save(self, project_root: Path, kinds: ProjectKinds) -> None:
        write_project_kinds(Path(project_root), kinds)


class MemoryProjectKindsStore:
    """In-memory store for tests / ephemeral sessions (still DI-bound)."""

    def __init__(self) -> None:
        self._by_root: dict[str, ProjectKinds] = {}

    def load(self, project_root: Path) -> ProjectKinds:
        key = str(Path(project_root).resolve())
        if key not in self._by_root:
            self._by_root[key] = ProjectKinds()
        # Return a copy-like reference the desk mutates; save snapshots it.
        return self._by_root[key]

    def save(self, project_root: Path, kinds: ProjectKinds) -> None:
        key = str(Path(project_root).resolve())
        self._by_root[key] = kinds
