"""YAML / step scripting over StudioDesk product verbs.

Host projects (Pale Blue Dot, Boulder Roll, FOLK, …) drive CurioShelf the same
way acceptance stories do — through the **injected** ``StudioDesk`` on a
session, not by importing the web harness:

* **Code** — ``HeadlessClient`` / ``PaleBlueDotClient`` / ``desk.do``
* **YAML** — ``run_yaml`` / ``python -m curioshelf.host.script path.yaml``

Supported YAML shapes:

1. **Host script** (minimal)::

       project: /path/to/curioshelf-project   # optional if already open
       steps:
         - do:
             ingest_bytes:
               entity_id: junk-burnt-wire
               state: still
               path: ./handmade.png

2. **User story** (``kind: user_story``) — same ``steps[].do`` shape as
   ``tests/stories/suites/**/stages/*.yaml``. Pass ``check_expect=True`` to
   enforce ``complete.expect`` (requires the curioshelf test helpers).

Placeholders ``{workspace}``, ``{assets_dir}``, ``{seed_dir}``, ``{stage_dir}``,
``{project}`` are substituted when those paths are provided.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any, Protocol

import yaml

from curioshelf.host.client import HeadlessClient

_PLACEHOLDER = re.compile(r"\{(workspace|stage_dir|assets_dir|seed_dir|project)\}")


class ScriptActionFailed(RuntimeError):
    """A host-script step's Studio verb returned ok=False."""

    def __init__(self, verb: str, result: dict[str, Any]) -> None:
        super().__init__(f"{verb} failed: {result.get('error') or result}")
        self.verb = verb
        self.result = result


class _Desk(Protocol):
    def do(self, verb: str, **params: Any) -> dict[str, Any]: ...

    def observe(self) -> dict[str, Any]: ...


def _subst(value: Any, mapping: dict[str, str]) -> Any:
    def repl(text: str) -> str:
        return _PLACEHOLDER.sub(lambda m: mapping.get(m.group(1), m.group(0)), text)

    if isinstance(value, str):
        return repl(value)
    if isinstance(value, list):
        return [_subst(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: _subst(v, mapping) for k, v in value.items()}
    return value


def _ok(desk: _Desk, verb: str, **params: Any) -> dict[str, Any]:
    res = desk.do(verb, **params)
    if not res.get("ok"):
        raise ScriptActionFailed(verb, res)
    return res


def run_steps(
    steps: list[dict[str, Any]],
    *,
    desk: _Desk | None = None,
    harness: Any | None = None,
    substitutions: dict[str, str] | None = None,
    stop_on_error: bool = True,
) -> dict[str, Any]:
    """Execute ``[{do: {verb: params}}, …]`` against Studio product verbs.

    Prefer ``desk=session.desk`` (DI-built). ``harness`` is accepted for
    story runners that already hold a ``StudioHarness`` (uses ``harness.desk``).
    """
    if desk is None and harness is not None:
        desk = harness.desk
    if desk is None:
        from curioshelf.web.session import reset_session

        desk = reset_session().desk

    mapping = dict(substitutions or {})
    last: dict[str, Any] = {}
    results: list[dict[str, Any]] = []

    for index, step in enumerate(steps):
        if not isinstance(step, dict) or "do" not in step:
            raise ValueError(f"step[{index}] needs do: {{verb: params}}")
        do = step["do"]
        if len(do) != 1:
            raise ValueError(
                f"step[{index}].do needs exactly one verb; got {sorted(do)}"
            )
        verb, params = next(iter(do.items()))
        if params is None:
            params = {}
        params = _subst(params, mapping)
        if not isinstance(params, dict):
            raise ValueError(f"step[{index}].do.{verb} must be a mapping")

        expect_error = step.get("expect_error")
        if expect_error:
            res = desk.do(verb, **params)
            if res.get("ok"):
                raise ScriptActionFailed(
                    verb,
                    {
                        "ok": True,
                        "error": (
                            f"step[{index}] {verb}: expected failure "
                            f"({expect_error!r}) but ok"
                        ),
                    },
                )
            err = str(res.get("error") or "")
            if expect_error not in err:
                raise ScriptActionFailed(
                    verb,
                    {
                        "ok": False,
                        "error": (
                            f"step[{index}] {verb}: error {err!r} "
                            f"missing {expect_error!r}"
                        ),
                    },
                )
            last = {"ok": False, "error": err, "verb": verb}
        else:
            try:
                last = _ok(desk, verb, **params)
            except ScriptActionFailed:
                if stop_on_error:
                    raise
                last = desk.do(verb, **params)
        results.append(
            {
                "ok": last.get("ok", True),
                "verb": verb,
                "result": {k: v for k, v in last.items() if k != "observe"},
            }
        )

    return {
        "ok": all(r.get("ok") for r in results) if results else True,
        "count": len(results),
        "results": results,
        "result": {k: v for k, v in last.items() if k != "observe"},
        "observe": desk.observe(),
    }


def run_yaml(
    path: str | Path,
    *,
    project_path: str | Path | None = None,
    workspace: str | Path | None = None,
    assets_dir: str | Path | None = None,
    seed_dir: str | Path | None = None,
    check_expect: bool = False,
) -> dict[str, Any]:
    """Load a host script or user-story YAML and run its steps."""
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected mapping")

    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError(f"{path}: steps must be a non-empty list")

    from curioshelf.web.session import reset_session

    session = reset_session()
    desk = session.desk

    proj = project_path or data.get("project") or data.get("project_path")
    mapping = {
        "workspace": str(workspace or ""),
        "stage_dir": str(path.parent),
        "assets_dir": str(assets_dir or ""),
        "seed_dir": str(seed_dir or ""),
        "project": str(proj or ""),
    }
    if proj:
        p = Path(_subst(str(proj), mapping))
        _ok(desk, "open_project", path=str(p))
        mapping["project"] = str(p)

    out = run_steps(steps, desk=desk, substitutions=mapping)
    out["script"] = {
        "path": str(path),
        "id": data.get("id"),
        "kind": data.get("kind") or "host_script",
        "title": data.get("title"),
    }

    if check_expect and (data.get("complete") or {}).get("expect"):
        try:
            from tests.stories.assertions import check_expect as story_check
        except ImportError as exc:
            raise RuntimeError(
                "check_expect=True requires curioshelf tests on PYTHONPATH"
            ) from exc
        bag = {
            "ok": out.get("ok"),
            "result": out.get("result"),
            "observe": out.get("observe"),
        }
        for spec in data["complete"]["expect"]:
            story_check(bag, _subst(spec, mapping))

    return out


def client_for_project(project_path: str | Path) -> HeadlessClient:
    """Convenience: HeadlessClient already pointed at a project root."""
    return HeadlessClient(project_path=project_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m curioshelf.host.script",
        description="Run a CurioShelf host YAML script (StudioDesk product verbs).",
    )
    parser.add_argument("script", type=Path, help="path to host script or user_story YAML")
    parser.add_argument(
        "--project",
        type=Path,
        default=None,
        help="project root (overrides YAML project:)",
    )
    parser.add_argument(
        "--check-expect",
        action="store_true",
        help="enforce complete.expect when present (needs tests on path)",
    )
    args = parser.parse_args(argv)
    try:
        out = run_yaml(
            args.script, project_path=args.project, check_expect=args.check_expect
        )
    except (OSError, ValueError, ScriptActionFailed) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(
        f"ok={out.get('ok')} steps={out.get('count')} "
        f"script={out.get('script', {}).get('path')}"
    )
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
