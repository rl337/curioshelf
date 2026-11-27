"""CMS session + project mode smoke tests (no FOLK deps)."""

from __future__ import annotations

import json
from pathlib import Path

from curioshelf.c23s import paths as c23s_paths
from curioshelf.cms_session import CmsSession
from curioshelf.projects.structure import ProjectMetadata, ProjectStructureManager


def _mini_universe(root: Path) -> Path:
    u = root / "universes" / "mini"
    u.mkdir(parents=True)
    (u / "s.fountain").write_text("INT. ROOM - DAY\n\nHI\n", encoding="utf-8")
    (u / "universe.json").write_text(
        json.dumps(
            {
                "universe_id": "mini",
                "sources": [
                    {
                        "source_id": "s",
                        "path": "s.fountain",
                        "format": "fountain",
                        "role": "screenplay_source",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return u


def test_cms_project_dirs_created(tmp_path: Path) -> None:
    mgr = ProjectStructureManager()
    meta = ProjectMetadata(name="p", description="", author="t")
    structure_path = tmp_path / "proj"
    assert mgr.create_project(structure_path, meta)
    # default game mode: no cms dirs required
    loaded = mgr.load_project(structure_path)
    assert loaded is not None
    assert loaded.mode == "game"

    # upgrade file to cms mode and recreate dirs
    data = json.loads((structure_path / "curioshelf.json").read_text())
    data["mode"] = "both"
    data["universe_id"] = "mini"
    (structure_path / "curioshelf.json").write_text(json.dumps(data))
    loaded2 = mgr.load_project(structure_path)
    assert loaded2 and loaded2.mode == "both"
    (structure_path / loaded2.c23s_root / "universes").mkdir(parents=True, exist_ok=True)
    (structure_path / loaded2.cas_root).mkdir(parents=True, exist_ok=True)
    assert (structure_path / "c23s" / "universes").is_dir()


def test_cms_session_ingest_and_ls(tmp_path: Path) -> None:
    c23s_paths.configure(root=tmp_path)
    _mini_universe(tmp_path)
    db = tmp_path / "production" / "c23s" / "universes" / "mini.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    session = CmsSession.open(repo_root=tmp_path, universe="mini", principal="mina.ashton")
    r = session.run("ingest", universe="mini", ref="ingest/mini")
    assert r.ok, r.stderr
    records = session.ls("main")
    assert any(k.startswith("source:") for k in records)
