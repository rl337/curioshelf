"""What code is this server running?  Reported by ``GET /api/v1/health`` so an operator can check a deployment.

``commit`` is the git commit the code was built from: the Docker image gets it as a build argument
(``CURIOSHELF_COMMIT``); a source checkout asks git; otherwise it is ``unknown``.
"""

from __future__ import annotations

import os
import subprocess
from functools import lru_cache
from pathlib import Path

from curioshelf import __version__


@lru_cache(maxsize=1)
def commit() -> str:
    env = os.environ.get("CURIOSHELF_COMMIT", "").strip()
    if env and env != "unknown":
        return env
    try:
        out = subprocess.run(
            ["git", "-C", str(Path(__file__).resolve().parent), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def health(service: str, **extra: object) -> dict[str, object]:
    c = commit()
    return {
        "status": "ok",
        "service": service,
        "version": __version__,
        "commit": c,
        "commit_short": c[:7] if c != "unknown" else c,
        "import_format": "curioshelf-import/1",
        **extra,
    }
