"""Host adapters + injectable host services.

Leaf services (``JobService``, ``TokenService``, ``HostPluginRegistry``) must
stay importable without pulling the web stack or StudioDesk. Client / YAML
entry points are resolved lazily so ``from curioshelf.host import JobService``
cannot create a host→web→host cycle.
"""

from __future__ import annotations

from typing import Any

from curioshelf.host.jobs import DefaultJobService, JobService
from curioshelf.host.plugins import DefaultHostPluginRegistry, HostPluginRegistry
from curioshelf.host.tokens import DefaultTokenService, TokenService

__all__ = [
    "DefaultHostPluginRegistry",
    "DefaultJobService",
    "DefaultTokenService",
    "HeadlessClient",
    "HostPluginRegistry",
    "JobService",
    "PaleBlueDotClient",
    "ScriptActionFailed",
    "TokenService",
    "client_for_project",
    "run_steps",
    "run_yaml",
]

_LAZY = {
    "HeadlessClient": ("curioshelf.host.client", "HeadlessClient"),
    "PaleBlueDotClient": ("curioshelf.host.pbd", "PaleBlueDotClient"),
    "ScriptActionFailed": ("curioshelf.host.script", "ScriptActionFailed"),
    "client_for_project": ("curioshelf.host.script", "client_for_project"),
    "run_steps": ("curioshelf.host.script", "run_steps"),
    "run_yaml": ("curioshelf.host.script", "run_yaml"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr = target
    import importlib

    return getattr(importlib.import_module(mod_name), attr)
