"""Studio action layer — product verbs shared by web, host clients, and stories.

Dependency direction (no cycles)::

    host.jobs / tokens / plugins / assets / gen / …   (leaf services)
            ↑
    curioshelf.studio.StudioDesk                      (action layer)
            ↑
    curioshelf.di.inject_studio_desk                  (composition root)
            ↑
    session / host.client / host.script / web.routes  (adapters)

Hosts call the same verbs via ``HeadlessClient``, YAML (``run_yaml``), or HTTP
``POST /api/v1/studio/do``. Do not import adapters from the desk.
"""

from curioshelf.studio.desk import (
    BASE_STRUCTURE,
    STRUCTURE,
    TOOLS,
    StudioDesk,
    structure_item,
)
from curioshelf.studio.harness import StudioActionFailed, StudioHarness

__all__ = [
    "BASE_STRUCTURE",
    "STRUCTURE",
    "TOOLS",
    "StudioActionFailed",
    "StudioDesk",
    "StudioHarness",
    "structure_item",
]
