"""Back-compat shim — action layer lives in ``curioshelf.studio``."""

from curioshelf.studio.desk import *  # noqa: F403
from curioshelf.studio.desk import (
    BASE_STRUCTURE,
    STRUCTURE,
    TOOLS,
    StudioDesk,
    structure_item,
)

__all__ = [
    "BASE_STRUCTURE",
    "STRUCTURE",
    "TOOLS",
    "StudioDesk",
    "structure_item",
]
