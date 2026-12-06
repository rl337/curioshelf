"""Project kinds domain (GA M1) — store + completeness services for DI."""

from curioshelf.kinds.completeness import (
    CompletenessService,
    DefaultCompletenessService,
)
from curioshelf.kinds.store import (
    FilesystemProjectKindsStore,
    MemoryProjectKindsStore,
    ProjectKindsStore,
)
from curioshelf.project_kinds import (
    DEFAULT_STATUS_LADDER,
    KindEntity,
    KindTemplate,
    ProjectKinds,
    StateSlot,
    load_kinds_file,
)

__all__ = [
    "DEFAULT_STATUS_LADDER",
    "CompletenessService",
    "DefaultCompletenessService",
    "FilesystemProjectKindsStore",
    "KindEntity",
    "KindTemplate",
    "MemoryProjectKindsStore",
    "ProjectKinds",
    "ProjectKindsStore",
    "StateSlot",
    "load_kinds_file",
]
