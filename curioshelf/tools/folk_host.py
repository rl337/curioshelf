"""Resolve the FOLK repo and run one-off generation scripts.

CurioShelf owns the tool *contracts*; FOLK owns the generation implementations under
``<repo>/tools/``. The FOLK pipeline calls ``curioshelf.tools.execute("folk.*", …)``;
these helpers locate the host repo and invoke the existing CLIs (or import Comfy).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any


def resolve_repo_root(repo_root: str | Path | None = None) -> Path:
    if repo_root:
        return Path(repo_root).expanduser().resolve()
    env = os.environ.get("FOLK_REPO_ROOT") or os.environ.get("CURIOSHELF_FOLK_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    # curioshelf as submodule: …/finder-of-lost-keys/curioshelf/curioshelf/tools → parents[3]
    here = Path(__file__).resolve()
    candidate = here.parents[3]
    if (candidate / "tools" / "emit_concept_dag.py").is_file():
        return candidate
    cwd = Path.cwd()
    if (cwd / "tools" / "emit_concept_dag.py").is_file():
        return cwd
    raise FileNotFoundError(
        "FOLK repo_root required (pass repo_root= or set FOLK_REPO_ROOT)"
    )


def folk_script(repo_root: Path, rel: str) -> Path:
    path = Path(repo_root) / rel
    if not path.is_file():
        raise FileNotFoundError(f"missing FOLK script: {path}")
    return path


def run_script(
    repo_root: Path,
    rel: str,
    argv: list[str],
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Run ``python <repo>/tools/…`` with argv; return structured result."""
    script = folk_script(repo_root, rel)
    cmd = [sys.executable, str(script), *argv]
    proc = subprocess.run(
        cmd,
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    return {
        "cmd": cmd,
        "code": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "script": str(script),
        "repo_root": str(repo_root),
    }


def ensure_tools_path(repo_root: Path) -> None:
    tools = str(Path(repo_root) / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)


def default_comfy_url(url: str | None = None) -> str:
    return url or os.environ.get("MECHA_COMFY_BASE_URL", "http://127.0.0.1:8188")
