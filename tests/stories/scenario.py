"""Load and run curioshelf ``kind: user_story`` YAML via StudioHarness.

Shape mirrors MechaHarness stages (narrative / implementation / validation +
environment → steps → complete) but verbs are StudioDesk product actions.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

import yaml

from curioshelf.web.session import reset_session
from curioshelf.web.studio_harness import StudioActionFailed, StudioHarness
from tests.stories.assertions import check_expect

_PLACEHOLDER = re.compile(r"\{(workspace|stage_dir|assets_dir|seed_dir)\}")


def _subst(
    value: Any,
    *,
    workspace: Path,
    stage_dir: Path,
    assets_dir: Path,
    seed_dir: Path | None = None,
) -> Any:
    mapping = {
        "workspace": str(workspace),
        "stage_dir": str(stage_dir),
        "assets_dir": str(assets_dir),
        "seed_dir": str(seed_dir or (assets_dir / "seed")),
    }

    def repl(text: str) -> str:
        return _PLACEHOLDER.sub(lambda m: mapping[m.group(1)], text)

    if isinstance(value, str):
        return repl(value)
    kwargs = {
        "workspace": workspace,
        "stage_dir": stage_dir,
        "assets_dir": assets_dir,
        "seed_dir": seed_dir,
    }
    if isinstance(value, list):
        return [_subst(v, **kwargs) for v in value]
    if isinstance(value, dict):
        return {k: _subst(v, **kwargs) for k, v in value.items()}
    return value


def load_story(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected mapping")
    if data.get("kind") != "user_story":
        raise ValueError(f"{path}: kind must be user_story")
    for required in (
        "id",
        "persona",
        "title",
        "narrative",
        "implementation",
        "validation",
        "steps",
        "complete",
    ):
        if required not in data:
            raise ValueError(f"{path}: missing {required}")
    if not data["steps"]:
        raise ValueError(f"{path}: steps must be non-empty")
    expect = (data.get("complete") or {}).get("expect")
    if not expect:
        raise ValueError(f"{path}: complete.expect required")
    return data


def discover_stages(suites_root: Path | None = None) -> list[Path]:
    root = suites_root or Path(__file__).resolve().parent / "suites"
    return sorted(root.glob("*/stages/*.yaml"))


def run_story(
    path: Path,
    *,
    workspace: Path | None = None,
) -> dict[str, Any]:
    """Execute one stage YAML; returns final observation bag for debugging."""
    story = load_story(path)
    stage_dir = path.parent
    assets_dir = stage_dir.parent / "assets" / story["id"]
    seed_dir = assets_dir / "seed"
    own_tmp = workspace is None
    workspace = workspace or Path(
        tempfile.mkdtemp(prefix=f"curioshelf-story-{story['id']}-")
    )
    workspace.mkdir(parents=True, exist_ok=True)

    # Materialize seed/ into workspace when present (game trees, plugin configs).
    if seed_dir.is_dir():
        for child in seed_dir.iterdir():
            dest = workspace / child.name
            if child.is_dir():
                if dest.exists():
                    shutil.rmtree(dest)
                shutil.copytree(child, dest)
            else:
                shutil.copy2(child, dest)

    reset_session()
    harness = StudioHarness()
    last: dict[str, Any] = {}
    subst_kw = {
        "workspace": workspace,
        "stage_dir": stage_dir,
        "assets_dir": assets_dir,
        "seed_dir": seed_dir,
    }

    try:
        for index, step in enumerate(story["steps"]):
            if not isinstance(step, dict) or "do" not in step:
                raise AssertionError(f"step[{index}] needs do: {{verb: params}}")
            do = step["do"]
            if len(do) != 1:
                raise AssertionError(
                    f"step[{index}].do needs exactly one verb; got {sorted(do)}"
                )
            verb, params = next(iter(do.items()))
            if params is None:
                params = {}
            params = _subst(params, **subst_kw)
            if not isinstance(params, dict):
                raise AssertionError(f"step[{index}].do.{verb} must be a mapping")

            expect_error = step.get("expect_error")
            if expect_error:
                res = harness.run(verb, **params)
                if res.get("ok"):
                    raise AssertionError(
                        f"step[{index}] {verb}: expected failure ({expect_error!r}) but ok"
                    )
                err = str(res.get("error") or "")
                if expect_error not in err:
                    raise AssertionError(
                        f"step[{index}] {verb}: error {err!r} missing {expect_error!r}"
                    )
                last = {
                    "ok": False,
                    "error": err,
                    "observe": harness.observe(),
                    "verb": verb,
                }
            else:
                try:
                    last = harness.ok(verb, **params)
                except StudioActionFailed as exc:
                    raise AssertionError(f"step[{index}] {verb} failed: {exc}") from exc

            bag = {
                "ok": last.get("ok", True),
                "verb": verb,
                "result": {k: v for k, v in last.items() if k != "observe"},
                "observe": harness.observe(),
            }
            for spec in step.get("expect") or []:
                check_expect(bag, _subst(spec, **subst_kw))

        final = {
            "ok": True,
            "observe": harness.observe(),
            "result": {k: v for k, v in last.items() if k != "observe"},
            "story_id": story["id"],
            "workspace": str(workspace),
        }
        for spec in story["complete"]["expect"]:
            check_expect(final, _subst(spec, **subst_kw))
        return final
    finally:
        if own_tmp:
            # leave workspace for inspection on failure — pytest tmp is preferred by callers
            pass


def materialize_files(files_json: Path, dest: Path) -> None:
    """Optional files.json seed (path → text), MechaHarness-compatible."""
    raw = json.loads(files_json.read_text(encoding="utf-8"))
    items = (
        raw
        if isinstance(raw, list)
        else [{"path": k, "content": v} for k, v in raw.items()]
    )
    for item in items:
        target = dest / item["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item["content"], encoding="utf-8")
