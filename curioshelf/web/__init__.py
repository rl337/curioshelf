"""CurioShelf web UI: FastAPI REST + static JS frontend.

Keep this package ``__init__`` import-light. Eagerly pulling ``create_app`` /
``StudioDesk`` here forced ``host.client → web.session → FastAPI`` and created
host↔web cycles. Adapters import submodules; action types live in
``curioshelf.studio``.
"""

from __future__ import annotations

from typing import Any

__all__ = ["create_app", "StudioDesk", "StudioHarness", "StudioActionFailed"]


def __getattr__(name: str) -> Any:
    if name == "create_app":
        from curioshelf.web.app import create_app

        return create_app
    if name == "StudioDesk":
        from curioshelf.studio import StudioDesk

        return StudioDesk
    if name == "StudioHarness":
        from curioshelf.studio import StudioHarness

        return StudioHarness
    if name == "StudioActionFailed":
        from curioshelf.studio import StudioActionFailed

        return StudioActionFailed
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
