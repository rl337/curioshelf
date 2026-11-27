"""Model registry hooks for the ``run`` op.

Host projects (e.g. FOLK) register tempest / LM factories. Curioshelf itself ships
an empty default registry plus ``scripted`` for harness tests.
"""

from __future__ import annotations

from typing import Any, Callable


def scripted(fn: Callable[..., str], label: str) -> Callable[[dict[str, Any]], tuple]:
    """Wrap any completer as a model factory (recorded when a cache is given)."""

    def factory(params: dict[str, Any]) -> tuple[Callable[..., str], str]:
        return fn, label

    return factory


def default_models() -> dict[str, Callable[[dict[str, Any]], tuple]]:
    """No built-in LM backends in curioshelf; FOLK overlays tempest models."""
    return {}
