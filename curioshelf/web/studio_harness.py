"""Back-compat shim — harness lives in ``curioshelf.studio``."""

from curioshelf.studio.harness import StudioActionFailed, StudioHarness

__all__ = ["StudioActionFailed", "StudioHarness"]
