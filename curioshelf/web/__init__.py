"""CurioShelf web UI: FastAPI REST + static JS frontend + studio desk harness."""

from curioshelf.web.app import create_app
from curioshelf.web.studio import StudioDesk
from curioshelf.web.studio_harness import StudioActionFailed, StudioHarness

__all__ = ["create_app", "StudioDesk", "StudioHarness", "StudioActionFailed"]
