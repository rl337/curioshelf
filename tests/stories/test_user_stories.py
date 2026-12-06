"""Parametrize MechaHarness-shaped story YAML through StudioHarness."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.stories.scenario import discover_stages, load_story, run_story

SUITES = Path(__file__).resolve().parent / "suites"
STAGES = discover_stages(SUITES)


@pytest.mark.parametrize("stage_path", STAGES, ids=lambda p: p.stem)
def test_user_story_stage(stage_path: Path, tmp_path: Path) -> None:
    story = load_story(stage_path)
    assert story["kind"] == "user_story"
    run_story(stage_path, workspace=tmp_path / story["id"])


def test_ga_01_stage_is_registered() -> None:
    stems = {p.stem for p in STAGES}
    assert "010_ga_01_project_kinds" in stems
