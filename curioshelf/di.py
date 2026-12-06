"""CurioShelf DI — pyiv Config + injector (DI-first product services).

StudioDesk is assembled from injected ``ProjectKindsStore`` and
``CompletenessService``. Prefer ``inject_studio_desk(session)`` over
``StudioDesk(...)`` with ad-hoc ``new`` stores.
"""

from __future__ import annotations

from typing import Any, Optional

from pyiv.injector import Config, get_injector

from curioshelf.kinds.completeness import CompletenessService, DefaultCompletenessService
from curioshelf.kinds.store import FilesystemProjectKindsStore, ProjectKindsStore


class CurioShelfConfig(Config):
    """Default product bindings for kinds / completeness."""

    def configure(self) -> None:
        self.register(ProjectKindsStore, FilesystemProjectKindsStore)
        self.register(CompletenessService, DefaultCompletenessService)


class MemoryKindsConfig(CurioShelfConfig):
    """Test/ephemeral: in-memory kinds store, still DI-bound."""

    def configure(self) -> None:
        from curioshelf.kinds.store import MemoryProjectKindsStore

        self.register(ProjectKindsStore, MemoryProjectKindsStore)
        self.register(CompletenessService, DefaultCompletenessService)


def get_curioshelf_injector(*, config: Optional[Config] = None) -> Any:
    """Return a pyiv injector for CurioShelf product services."""
    return get_injector(config if config is not None else CurioShelfConfig())


def inject_studio_desk(session: Any, *, config: Optional[Config] = None) -> Any:
    """Build ``StudioDesk`` with DI-provided store + completeness."""
    from curioshelf.web.studio import StudioDesk

    inj = get_curioshelf_injector(config=config)
    return StudioDesk(
        session=session,
        kinds_store=inj.inject(ProjectKindsStore),
        completeness=inj.inject(CompletenessService),
    )
