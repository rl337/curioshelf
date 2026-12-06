"""CurioShelf DI — pyiv Config + injector (DI-first product services).

StudioDesk is assembled from injected product services. Prefer
``inject_studio_desk(session)`` over ``StudioDesk(...)`` with ad-hoc ``new``.
"""

from __future__ import annotations

from typing import Any, Optional

from pyiv.injector import Config, get_injector

from curioshelf.assets.cas import ContentAddressedStore, FilesystemCas
from curioshelf.assets.manifest import (
    DefaultManifestRoundTrip,
    ManifestRoundTripService,
)
from curioshelf.assets.measure import ImageMeasureService, PillowImageMeasure
from curioshelf.host.jobs import DefaultJobService, JobService
from curioshelf.host.plugins import DefaultHostPluginRegistry, HostPluginRegistry
from curioshelf.host.tokens import DefaultTokenService, TokenService
from curioshelf.kinds.completeness import (
    CompletenessService,
    DefaultCompletenessService,
)
from curioshelf.kinds.store import FilesystemProjectKindsStore, ProjectKindsStore


class CurioShelfConfig(Config):
    """Default product bindings for kinds / assets / host."""

    def configure(self) -> None:
        self.register(ProjectKindsStore, FilesystemProjectKindsStore)
        self.register(CompletenessService, DefaultCompletenessService)
        self.register(ImageMeasureService, PillowImageMeasure)
        self.register(ContentAddressedStore, FilesystemCas)
        self.register(ManifestRoundTripService, DefaultManifestRoundTrip)
        self.register(HostPluginRegistry, DefaultHostPluginRegistry)
        self.register(JobService, DefaultJobService)
        self.register(TokenService, DefaultTokenService)


class MemoryKindsConfig(CurioShelfConfig):
    """Test/ephemeral: in-memory kinds store, still DI-bound."""

    def configure(self) -> None:
        from curioshelf.kinds.store import MemoryProjectKindsStore

        super().configure()
        self.register(ProjectKindsStore, MemoryProjectKindsStore)


def get_curioshelf_injector(*, config: Optional[Config] = None) -> Any:
    """Return a pyiv injector for CurioShelf product services."""
    return get_injector(config if config is not None else CurioShelfConfig())


def inject_studio_desk(session: Any, *, config: Optional[Config] = None) -> Any:
    """Build ``StudioDesk`` with DI-provided product services."""
    from curioshelf.web.studio import StudioDesk

    inj = get_curioshelf_injector(config=config)
    return StudioDesk(
        session=session,
        kinds_store=inj.inject(ProjectKindsStore),
        completeness=inj.inject(CompletenessService),
        measure=inj.inject(ImageMeasureService),
        cas=inj.inject(ContentAddressedStore),
        manifest=inj.inject(ManifestRoundTripService),
        plugins=inj.inject(HostPluginRegistry),
        jobs=inj.inject(JobService),
        tokens=inj.inject(TokenService),
    )
