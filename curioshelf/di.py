"""CurioShelf DI — pyiv Config + injector (DI-first product services).

StudioDesk is assembled from injected product services. Prefer
``inject_studio_desk(session)`` over ``StudioDesk(...)`` with ad-hoc ``new``.
"""

from __future__ import annotations

from typing import Any, Optional

from pyiv.injector import Config, get_injector

from curioshelf.assets.acquire import AcquireService, DefaultAcquireService
from curioshelf.assets.binding import (
    ArtifactCommitService,
    DefaultArtifactCommitService,
)
from curioshelf.assets.cas import ContentAddressedStore, FilesystemCas
from curioshelf.assets.manifest import (
    DefaultManifestRoundTrip,
    ManifestRoundTripService,
)
from curioshelf.assets.measure import ImageMeasureService, PillowImageMeasure
from curioshelf.assets.mesh import DefaultMeshMeasure, MeshMeasureService
from curioshelf.assets.svg import DefaultSvgMeasure, SvgMeasureService
from curioshelf.audio import AudioService, DefaultAudioService
from curioshelf.avatars import AvatarService, DefaultAvatarService
from curioshelf.gen import (
    CandidateService,
    ContractService,
    DefaultCandidateService,
    DefaultContractService,
    DefaultGenService,
    DefaultProduceGraphService,
    GenService,
    ProduceGraphService,
)
from curioshelf.gen.profiles import DefaultImageModelRegistry
from curioshelf.gen.raster import ImageModelRegistry
from curioshelf.host.jobs import DefaultJobService, JobService
from curioshelf.host.plugins import DefaultHostPluginRegistry, HostPluginRegistry
from curioshelf.host.tokens import DefaultTokenService, TokenService
from curioshelf.kinds.completeness import (
    CompletenessService,
    DefaultCompletenessService,
)
from curioshelf.kinds.store import FilesystemProjectKindsStore, ProjectKindsStore
from curioshelf.l10n import DefaultL10nService, L10nService
from curioshelf.packs import DefaultPackService, PackService
from curioshelf.scene3d import DefaultScene3DService, Scene3DService


class CurioShelfConfig(Config):
    """Default product bindings for kinds / assets / host / gen / packs."""

    def configure(self) -> None:
        self.register(ProjectKindsStore, FilesystemProjectKindsStore)
        self.register(CompletenessService, DefaultCompletenessService)
        self.register(ImageMeasureService, PillowImageMeasure)
        self.register(ContentAddressedStore, FilesystemCas)
        self.register(ManifestRoundTripService, DefaultManifestRoundTrip)
        self.register(HostPluginRegistry, DefaultHostPluginRegistry)
        self.register(JobService, DefaultJobService)
        self.register(TokenService, DefaultTokenService)
        self.register(ImageModelRegistry, DefaultImageModelRegistry)
        self.register(GenService, DefaultGenService)
        self.register(CandidateService, DefaultCandidateService)
        self.register(ContractService, DefaultContractService)
        self.register(ProduceGraphService, DefaultProduceGraphService)
        self.register(ArtifactCommitService, DefaultArtifactCommitService)
        self.register(AcquireService, DefaultAcquireService)
        self.register(MeshMeasureService, DefaultMeshMeasure)
        self.register(SvgMeasureService, DefaultSvgMeasure)
        self.register(PackService, DefaultPackService)
        self.register(AvatarService, DefaultAvatarService)
        self.register(L10nService, DefaultL10nService)
        self.register(AudioService, DefaultAudioService)
        self.register(Scene3DService, DefaultScene3DService)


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
    measure = inj.inject(ImageMeasureService)
    produce = inj.inject(ProduceGraphService)
    models = inj.inject(ImageModelRegistry)
    gen = DefaultGenService(models=models)
    commit = DefaultArtifactCommitService(measure=measure, produce=produce)
    acquire = DefaultAcquireService(commit=commit, gen=gen)
    scene3d = DefaultScene3DService(commit=commit)
    return StudioDesk(
        session=session,
        kinds_store=inj.inject(ProjectKindsStore),
        completeness=inj.inject(CompletenessService),
        measure=measure,
        cas=inj.inject(ContentAddressedStore),
        manifest=inj.inject(ManifestRoundTripService),
        plugins=inj.inject(HostPluginRegistry),
        jobs=inj.inject(JobService),
        tokens=inj.inject(TokenService),
        gen=gen,
        candidates=inj.inject(CandidateService),
        contracts=inj.inject(ContractService),
        produce=produce,
        commit=commit,
        acquire=acquire,
        mesh=inj.inject(MeshMeasureService),
        svg=inj.inject(SvgMeasureService),
        packs=inj.inject(PackService),
        avatars=inj.inject(AvatarService),
        l10n=inj.inject(L10nService),
        audio=inj.inject(AudioService),
        scene3d=scene3d,
    )
