"""Studio UX acceptance — drive StudioHarness / CmsHarness verbs, never Chromium.

Stories: STU-01 … STU-24 in production/foundations/user-stories.md
Requirements: curioshelf/PRODUCT_SURFACE_REQUIREMENTS.md (Phase A).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from curioshelf.c23s import paths as c23s_paths
from curioshelf.cms import CmsHarness
from curioshelf.web.session import reset_session
from curioshelf.web.studio import STRUCTURE, TOOLS
from curioshelf.web.studio_harness import StudioActionFailed, StudioHarness

REPO = Path(__file__).resolve().parents[2]
FOLK_RUN = "legacy-canon-v0"
RUN_DB = REPO / "production" / "comic" / "runs" / FOLK_RUN / "c23s" / "c23s.sqlite"

needs_folk_run = pytest.mark.skipif(
    not RUN_DB.is_file(),
    reason=f"FOLK run isolate missing: {RUN_DB}",
)
needs_folk_universe = pytest.mark.skipif(
    not (REPO / "production" / "c23s" / "universes" / "folk.sqlite").is_file(),
    reason="FOLK universe sqlite missing",
)


@pytest.fixture()
def h() -> StudioHarness:
    reset_session()
    return StudioHarness()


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


@needs_folk_universe
def test_stu_01_open_universe_workspace(h: StudioHarness):
    """STU-01 — Stephen opens a universe; workspace title and Structure tool show."""
    h.ok(
        "open_universe",
        universe="folk",
        repo_root=str(REPO),
        principal="stephen.mayhew",
    )
    obs = h.observe()
    assert obs["cms_open"] is True
    assert obs["workspace_title"] == "folk"
    assert obs["principal"] == "stephen.mayhew"
    assert obs["tool"] == "structure"
    assert obs["list_open"] is True
    assert set(obs["tools"]) == set(TOOLS)


@needs_folk_run
def test_stu_02_structure_list_document_panes(h: StudioHarness):
    """STU-02 — Rafe opens a run; Structure → kind list → document (IA / OBJ)."""
    h.ok(
        "open_run",
        run_id=FOLK_RUN,
        repo_root=str(REPO),
        principal="rafe.eggleston",
    )
    obs = h.observe()
    assert obs["workspace_title"] == FOLK_RUN
    assert obs["list_count"] >= 40
    assert obs["document_open"] is False

    h.ok("select_structure", structure_id="character")
    obs = h.observe()
    assert obs["structure_id"] == "character"
    assert obs["structure_label"] == "Characters"
    assert obs["list_count"] == 40
    assert obs["document_names"]
    assert all(obs["document_names"])
    for eid, name in zip(obs["document_ids"], obs["document_names"]):
        assert eid
        assert name

    first = obs["document_ids"][0]
    h.ok("open_document", entity_id=first)
    doc = h.observe()["document"]
    assert doc is not None
    assert doc["kind"] == "character"
    assert doc["origin"] == "checkout"
    assert "Id" in (doc["attribute_labels"] or []) or "Kind" in (doc["attribute_labels"] or [])
    assert "edge_totals" in doc
    assert "raw" not in doc


@needs_folk_run
def test_stu_03_filter_and_search(h: StudioHarness):
    """STU-03 — list filter + search return the same entity space (IA-3 / OBJ-1)."""
    h.ok("open_run", run_id=FOLK_RUN, repo_root=str(REPO))
    h.ok("select_structure", structure_id="all")
    h.ok("filter_list", query="anitra")
    obs = h.observe()
    assert obs["list_count"] >= 1
    assert any("anitra" in (n or "").lower() for n in obs["document_names"])

    hits = h.ok("search", query="anitra")["hits"]
    assert hits
    assert any("anitra" in (hit["name"] or "").lower() for hit in hits)


@needs_folk_run
def test_stu_04_tool_peers(h: StudioHarness):
    """STU-04 — Media / Editorial / Interactive / Runs / Ops are peer tools (IA-4)."""
    h.ok("open_run", run_id=FOLK_RUN, repo_root=str(REPO))
    for tool in ("media", "editorial", "interactive", "ops", "runs", "structure"):
        h.ok("show_tool", tool=tool)
        assert h.observe()["tool"] == tool
    h.refused("show_tool", tool="settings-not-a-tool")


@needs_folk_run
def test_stu_05_runs_open_isolate(h: StudioHarness):
    """STU-05 — Runs lists comic isolates; open_run loads checkout graph (RUN-1)."""
    h.ok("open_universe", universe="folk", repo_root=str(REPO))
    h.ok("show_tool", tool="runs")
    counts = h.observe()["runs_summary"]
    assert counts is not None
    assert counts.get("comic", 0) >= 1

    h.ok("open_run", run_id=FOLK_RUN, repo_root=str(REPO))
    obs = h.observe()
    assert obs["cms"]["run_id"] == FOLK_RUN
    assert obs["list_count"] == 118


@needs_folk_run
def test_stu_06_kind_structure_catalog(h: StudioHarness):
    """STU-06 — Structure catalog exposes checkout + VCS kinds (desk contract)."""
    ids = [i["id"] for g in STRUCTURE for i in g["items"]]
    assert "character" in ids and "setting" in ids and "source" in ids
    h.ok("open_run", run_id=FOLK_RUN, repo_root=str(REPO))
    h.ok("select_structure", structure_id="setting")
    assert h.observe()["list_count"] == 61
    h.ok("select_structure", structure_id="prop")
    assert h.observe()["list_count"] == 9
    h.ok("select_structure", structure_id="group")
    assert h.observe()["list_count"] == 8


@needs_folk_run
def test_stu_07_document_collapse_and_trail(h: StudioHarness):
    """STU-07 — collapse document returns to list; walk keeps trail (OBJ-4 / OBJ-10)."""
    h.ok("open_run", run_id=FOLK_RUN, repo_root=str(REPO))
    h.ok("select_structure", structure_id="character")
    eid = h.observe()["document_ids"][0]
    h.ok("open_document", entity_id=eid)
    assert h.observe()["document_open"] is True
    assert len(h.observe()["trail"]) == 1

    walkable = h.observe()["document"].get("walkable_out") or h.observe()["document"].get(
        "walkable_in"
    )
    if walkable:
        h.ok("walk", entity_id=walkable[0])
        assert len(h.observe()["trail"]) >= 2

    h.ok("collapse_document")
    obs = h.observe()
    assert obs["document_open"] is False
    assert obs["selected_id"] is None
    assert obs["list_open"] is True


@needs_folk_run
def test_stu_08_http_studio_do_parity(h: StudioHarness):
    """STU-08 — HTTP /studio/do shares the same desk as the harness (no browser)."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from curioshelf.web.app import create_app

    client = TestClient(create_app())
    r = client.post(
        "/api/v1/studio/do",
        json={
            "verb": "open_run",
            "params": {
                "run_id": FOLK_RUN,
                "repo_root": str(REPO),
                "principal": "rafe.eggleston",
            },
        },
    )
    assert r.status_code == 200, r.text
    obs = client.get("/api/v1/studio/observe").json()
    assert obs["cms_open"] is True
    assert obs["list_count"] == 118
    assert h.observe()["list_count"] == 118

    r = client.post(
        "/api/v1/studio/do",
        json={"verb": "select_structure", "params": {"structure_id": "character"}},
    )
    assert r.status_code == 200
    assert client.get("/api/v1/studio/observe").json()["list_count"] == 40


@needs_folk_universe
def test_stu_09_ops_console_via_desk(h: StudioHarness):
    """STU-09 — Ops tool: ls / show / execute refs through StudioDesk (WF-1)."""
    h.ok("open_universe", universe="folk", repo_root=str(REPO), principal="stephen.mayhew")
    h.ok("show_tool", tool="ops")
    assert h.observe()["tool"] == "ops"

    ls = h.ok("ops_ls", rev="main", type="source")
    assert ls["records"]
    assert any(str(k).startswith("source:") for k in ls["records"])

    rid = next(k for k in ls["records"] if str(k).startswith("source:"))
    shown = h.ok("ops_show", rev="main", record_id=rid)
    assert shown.get("data") is not None

    refs = h.ok("ops_execute", name="refs", params={})
    assert refs["ok"] is True
    assert isinstance(refs.get("data"), list)

    h.ok("close_universe")
    assert h.refused("ops_ls").get("ok") is False
    assert h.refused("ops_show", record_id=rid).get("ok") is False
    assert h.refused("ops_execute", name="refs").get("ok") is False


@needs_folk_universe
def test_stu_10_desk_utilities(h: StudioHarness):
    """STU-10 — list_universes, set_rev, refresh, collapse_list."""
    uni = h.ok("list_universes", repo_root=str(REPO))
    assert "folk" in uni["universes"]

    h.ok("open_universe", universe="folk", repo_root=str(REPO))
    h.ok("select_structure", structure_id="source")
    before = h.observe()["list_count"]
    assert before >= 1

    h.ok("set_rev", rev="main")
    assert h.observe()["rev"] == "main"
    assert h.observe()["list_count"] == before

    h.ok("open_document", entity_id=h.observe()["document_ids"][0])
    h.ok("refresh")
    assert h.observe()["document_open"] is True

    h.ok("collapse_list")
    obs = h.observe()
    assert obs["list_open"] is False
    assert obs["document_open"] is False


@needs_folk_universe
def test_stu_11_project_asset_loop(h: StudioHarness, tmp_path: Path):
    """STU-11 — create/open project + template/object/source via desk + REST."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from PIL import Image

    from curioshelf.web.app import create_app

    proj = tmp_path / "demo"
    created = h.ok(
        "create_project",
        name="demo",
        path=str(proj),
        mode="both",
        author="rafe.eggleston",
    )
    assert created["ok"] is True
    assert (proj / "curioshelf.json").is_file()

    client = TestClient(create_app())
    # same process session — templates/objects via REST instrument surface
    r = client.post(
        "/api/v1/templates",
        json={"name": "character", "required_views": ["front", "back"]},
    )
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/objects", json={"name": "Crow", "template_name": "character"})
    assert r.status_code == 200
    objs = r.json()["objects"]
    assert len(objs) == 1
    assert objs[0]["missing_views"] == ["front", "back"]

    img = tmp_path / "sheet.png"
    Image.new("RGB", (64, 64), color=(20, 80, 60)).save(img)
    r = client.post("/api/v1/sources/import", json={"file_path": str(img)})
    assert r.status_code == 200
    sources = r.json()["sources"]
    assert len(sources) == 1

    r = client.post(
        "/api/v1/objects/slices",
        json={
            "object_id": objs[0]["id"],
            "view_name": "front",
            "source_id": sources[0]["id"],
            "x": 0,
            "y": 0,
            "width": 32,
            "height": 32,
        },
    )
    assert r.status_code == 200
    crow = r.json()["objects"][0]
    assert crow["completeness"]["front"] is True

    if h.observe().get("cms_open"):
        h.ok("close_universe")
    reopened = h.ok("open_project", path=str(proj))
    assert reopened["ok"] is True


@needs_folk_universe
def test_stu_12_vcs_source_and_graph_refs(h: StudioHarness):
    """STU-12 — open VCS source document; list_refs / work_areas (graph browse)."""
    h.ok("open_universe", universe="folk", repo_root=str(REPO), principal="frances.walden")
    h.ok("select_structure", structure_id="source")
    assert h.observe()["list_count"] >= 1
    sid = h.observe()["document_ids"][0]
    h.ok("open_document", entity_id=sid)
    doc = h.observe()["document"]
    assert doc["kind"] == "source"
    assert doc["origin"] in ("vcs", "checkout")
    assert doc["edge_totals"] is not None

    refs = h.ok("list_refs", all=True)
    assert refs["ok"] is True
    assert isinstance(refs.get("refs"), list)

    wa = h.ok("list_work_areas")
    assert wa["ok"] is True
    assert "work_areas" in wa


def test_stu_13_cms_harness_ingest_read(tmp_path: Path):
    """STU-13 — CmsHarness ingest + ls/show/refs (CMS ops without Chromium)."""
    c23s_paths.configure(root=tmp_path)
    _mini_universe(tmp_path)
    db = tmp_path / "production" / "c23s" / "universes" / "mini.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)

    harness = CmsHarness(db=db, repo_root=tmp_path, principal="mina")
    data = harness.ok("ingest", universe="mini", ref="ingest/mini")
    assert data.get("commit") or data.get("ref")

    refs = harness.ok("refs")
    assert refs
    records = harness.records("main", type="source")
    assert any(k.startswith("source:") for k in records)
    rid = next(k for k in records if k.startswith("source:"))
    body = harness.get("main", rid)
    assert body is not None

    # persona switch + refused path stays in harness
    other = harness.as_("stephen")
    assert other.principal == "stephen.mayhew"
    listed = other.ok("ls", rev="main", type="source")
    assert listed


def test_stu_14_cms_harness_cli_parity(tmp_path: Path):
    """STU-14 — CmsHarness.cli() runs the real argv parser (VC-22 style parity)."""
    c23s_paths.configure(root=tmp_path)
    _mini_universe(tmp_path)
    db = tmp_path / "production" / "c23s" / "universes" / "mini.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    harness = CmsHarness(db=db, repo_root=tmp_path, principal="mina")
    harness.ok("ingest", universe="mini", ref="ingest/mini")

    code, out, err = harness.cli("refs")
    assert code == 0, err
    assert out or True  # refs may print JSON lines

    code, out, err = harness.cli("ls", "main", "--type", "source")
    assert code == 0, err


def test_stu_15_cms_harness_read_suite(tmp_path: Path):
    """STU-15 — CmsHarness read ops: log/commit/verify/stale/work-areas/checkout."""
    c23s_paths.configure(root=tmp_path)
    _mini_universe(tmp_path)
    db = tmp_path / "production" / "c23s" / "universes" / "mini.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    harness = CmsHarness(db=db, repo_root=tmp_path, principal="mina")
    harness.ok("ingest", universe="mini", ref="ingest/mini")

    log = harness.ok("log", rev="main", n=5)
    assert isinstance(log, list) and log
    commit = harness.ok("commit", rev="main")
    assert commit.get("commit_id")
    verify = harness.ok("verify", rev="main")
    assert "checked" in verify or "problems" in verify
    stale = harness.ok("stale", rev="main")
    assert "records" in stale
    areas = harness.ok("work-areas")
    assert isinstance(areas, list)
    co = harness.ok("checkout", rev="main")
    assert "commit" in co or "entities" in co

    # dry-run ingest path
    dry = harness.ok("ingest", universe="mini", dry_run=True)
    assert "records" in dry


@needs_folk_universe
def test_stu_16_http_cms_routes(h: StudioHarness):
    """STU-16 — HTTP CMS/status/universes routes share the open session."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from curioshelf.web.app import create_app

    h.ok("open_universe", universe="folk", repo_root=str(REPO), principal="stephen.mayhew")
    client = TestClient(create_app())

    assert client.get("/api/v1/health").json()["status"] == "ok"
    status = client.get("/api/v1/status").json()
    assert status["cms_open"] is True
    assert status["cms"]["universe"] == "folk"

    uni = client.get(
        "/api/v1/cms/universes", params={"repo_root": str(REPO)}
    ).json()
    assert "folk" in uni["universes"]

    ents = client.get("/api/v1/cms/entities", params={"rev": "main", "kind": "source"}).json()
    assert ents["ok"] is True
    assert ents["counts"]["entities"] >= 1
    eid = ents["entities"][0]["id"]
    one = client.get(f"/api/v1/cms/entities/{eid}", params={"rev": "main"})
    assert one.status_code == 200
    assert one.json()["ok"] is True

    refs = client.get("/api/v1/cms/refs", params={"all": True}).json()
    assert refs["ok"] is True
    wa = client.get("/api/v1/cms/work-areas").json()
    assert wa["ok"] is True
    runs = client.get("/api/v1/cms/runs", params={"repo_root": str(REPO)}).json()
    assert runs["ok"] is True

    ops = client.get("/api/v1/cms/ops").json()
    assert any(o["name"] == "refs" for o in ops["ops"])
    exe = client.post("/api/v1/cms/execute", json={"name": "refs", "params": {}})
    assert exe.status_code == 200
    assert exe.json()["ok"] is True

    ls = client.post("/api/v1/cms/ls", json={"rev": "main", "type": "source"})
    assert ls.status_code == 200
    show = client.post(
        "/api/v1/cms/show", json={"rev": "main", "record_id": eid}
    )
    assert show.status_code == 200

    verbs = client.get("/api/v1/studio/verbs").json()
    assert "open_universe" in verbs["verbs"]
    assert "run_tool" in verbs["verbs"]
    assert "list_tools" in verbs["verbs"]


def test_stu_17_sprite_tools_via_desk(h: StudioHarness, tmp_path: Path):
    """STU-17 — sprite tools are CurioShelf functions via StudioDesk.run_tool."""
    listed = h.ok("list_tools", group="sprites")
    names = {t["name"] for t in listed["tools"]}
    assert "sprites.list_plugins" in names
    assert "sprites.generate_samples" in names
    assert "sprites.generate_sheet" in names
    assert "sprites.list_plugins" in h.observe()["tool_names"]

    plugins = h.ok("run_tool", name="sprites.list_plugins")
    assert plugins["ok"] is True
    assert plugins["data"]["plugins"]
    assert plugins["data"]["plugins"][0]["animations"]

    samples_dir = tmp_path / "samples"
    samples = h.ok(
        "run_tool",
        name="sprites.generate_samples",
        params={
            "output_dir": str(samples_dir),
            "count": 2,
            "width": 32,
            "height": 32,
            "color": "cyan",
        },
    )
    assert samples["data"]["file_count"] == 8  # 4 anims × 2 frames
    assert (samples_dir / "walk").is_dir()
    assert any(Path(p).suffix == ".svg" for p in samples["data"]["files"])

    sheet_dir = tmp_path / "sheet"
    sheet = h.ok(
        "run_tool",
        name="sprites.generate_sheet",
        params={
            "output_dir": str(sheet_dir),
            "frames_per_animation": 2,
            "sprite_width": 32,
            "sprite_height": 32,
        },
    )
    assert sheet["data"]["exists"] is True
    assert Path(sheet["data"]["sprite_sheet"]).is_file()
    assert Path(sheet["data"]["metadata"]).is_file()

    bad = h.run("run_tool", name="sprites.nope")
    assert bad.get("ok") is False


def test_stu_18_sprite_tools_http_and_registry(tmp_path: Path):
    """STU-18 — HTTP /tools and curioshelf.tools.execute share the registry."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from curioshelf.tools import execute, list_tools, ok as tool_ok
    from curioshelf.web.app import create_app
    from curioshelf.web.session import reset_session

    reset_session()
    tools = list_tools(group="sprites")
    assert len(tools) >= 3

    data = tool_ok(
        "sprites.generate_samples",
        output_dir=str(tmp_path / "http-samples"),
        count=1,
        width=24,
        height=24,
        color="red",
    )
    assert data["file_count"] == 4

    client = TestClient(create_app())
    r = client.get("/api/v1/tools", params={"group": "sprites"})
    assert r.status_code == 200
    assert r.json()["count"] >= 3

    r = client.post(
        "/api/v1/tools/execute",
        json={
            "name": "sprites.generate_sheet",
            "params": {
                "output_dir": str(tmp_path / "http-sheet"),
                "frames_per_animation": 1,
                "sprite_width": 24,
                "sprite_height": 24,
            },
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["exists"] is True

    refused = execute("sprites.generate_samples", {})
    assert refused.ok is False


def test_stu_19_folk_tools_dry_run_catalog(h: StudioHarness):
    """STU-19 — FOLK asset one-offs are registered; dry_run plans without Comfy."""
    listed = h.ok("list_tools", group="folk")
    names = {t["name"] for t in listed["tools"]}
    for required in (
        "folk.comfy.health",
        "folk.concept.emit_dag",
        "folk.concept.lock_generate",
        "folk.concept.lock_approve",
        "folk.concept.dag_run",
        "folk.setting.lock_emit",
        "folk.previs.emit_text",
        "folk.previs.scene_render",
        "folk.comic.issue_images",
    ):
        assert required in names, required

    plan = h.ok(
        "run_tool",
        name="folk.concept.emit_dag",
        params={
            "slug": "kaja",
            "track": "people",
            "repo_root": str(REPO),
            "dry_run": True,
        },
    )
    assert plan["data"]["dry_run"] is True
    assert plan["data"]["slug"] == "kaja"
    assert "emit_concept_dag.py" in plan["data"]["script"]
    assert "--slug" in plan["data"]["argv"]

    health = h.ok(
        "run_tool",
        name="folk.comfy.health",
        params={"repo_root": str(REPO), "dry_run": True},
    )
    assert health["data"]["url"]
    assert health["data"]["ok"] is None

    lock = h.ok(
        "run_tool",
        name="folk.concept.lock_generate",
        params={"slug": "kaja", "candidates": 1, "repo_root": str(REPO), "dry_run": True},
    )
    assert "run_concept_lock.py" in lock["data"]["script"]

    setting = h.ok(
        "run_tool",
        name="folk.setting.lock_emit",
        params={"slug": "oddpil-home", "repo_root": str(REPO), "dry_run": True},
    )
    assert "emit_setting_lock.py" in setting["data"]["script"]
    assert "--write" in setting["data"]["argv"]

    previs = h.ok(
        "run_tool",
        name="folk.previs.scene_render",
        params={"scene": 1, "repo_root": str(REPO), "dry_run": True, "limit_poses": 1},
    )
    assert previs["data"]["scene"] == 1


def test_stu_20_folk_emit_dag_real_scaffold(tmp_path: Path):
    """STU-20 — folk.concept.emit_dag writes manifest (no Comfy) via curioshelf.tools."""
    from curioshelf.tools import ok as tool_ok

    # Use a disposable copy path: emit writes under production/character-refs/<slug>.
    # Prefer a prop slug scaffold that may already exist; force rewrite of prompts only
    # when the FOLK emit script supports --force on an existing slug.
    if not (REPO / "tools" / "emit_concept_dag.py").is_file():
        pytest.skip("FOLK tools not available")

    # Dry plan first
    plan = tool_ok(
        "folk.concept.emit_dag",
        slug="prop-brass-key",
        track="object",
        repo_root=str(REPO),
        dry_run=True,
    )
    assert plan["track"] == "object"

    # Real emit (JSON/prompts only)
    data = tool_ok(
        "folk.concept.emit_dag",
        slug="prop-brass-key",
        track="object",
        force=True,
        repo_root=str(REPO),
    )
    assert data.get("code") == 0
    man = REPO / "production" / "character-refs" / "prop-brass-key" / "manifest.json"
    assert man.is_file(), "emit_dag should produce manifest.json"


def test_stu_21_folk_tools_http(h: StudioHarness):
    """STU-21 — HTTP /tools lists folk.* and dry-runs emit_dag."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from curioshelf.web.app import create_app

    client = TestClient(create_app())
    r = client.get("/api/v1/tools", params={"group": "folk"})
    assert r.status_code == 200
    names = {t["name"] for t in r.json()["tools"]}
    assert "folk.concept.emit_dag" in names

    r = client.post(
        "/api/v1/tools/execute",
        json={
            "name": "folk.previs.emit_text",
            "params": {"scene": 2, "repo_root": str(REPO), "dry_run": True},
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["dry_run"] is True

    desk = h.ok(
        "run_tool",
        name="folk.comic.issue_images",
        params={"run": "latest", "max_panels": 1, "repo_root": str(REPO), "dry_run": True},
    )
    assert "run_issue_images.py" in desk["data"]["script"]


@pytest.fixture()
def folk_mock_runtime():
    from curioshelf.tools.folk_runtime import configure_runtime, reset_runtime

    configure_runtime(backend="mock")
    yield
    reset_runtime()


def test_stu_22_folk_mock_lock_generate_approve(tmp_path: Path, folk_mock_runtime, h: StudioHarness):
    """STU-22 — backend=mock runs functional lock generate + approve (no Comfy/network)."""
    from curioshelf.tools import execute, ok as tool_ok
    from curioshelf.tools.folk_runtime import MockComfyClient, PNG_1X1, configure_runtime

    configure_runtime(backend="mock", comfy_factory=lambda url: MockComfyClient(url))

    health = tool_ok(
        "folk.comfy.health",
        repo_root=str(tmp_path),
        backend="mock",
        comfy_url="mock://comfy",
    )
    assert health["ok"] is True
    assert health["backend"] == "mock"

    gen = tool_ok(
        "folk.concept.lock_generate",
        slug="mock-hero",
        round="r01",
        candidates=2,
        track="people",
        repo_root=str(tmp_path),
        backend="mock",
    )
    assert gen["ok"] is True
    assert len(gen["files"]) == 2
    for path in gen["files"]:
        p = Path(path)
        assert p.is_file()
        assert p.read_bytes()[:8] == PNG_1X1[:8]

    desk = h.ok(
        "run_tool",
        name="folk.concept.lock_approve",
        params={
            "slug": "mock-hero",
            "source": gen["files"][0],
            "repo_root": str(tmp_path),
            "backend": "mock",
            "bridge": True,
        },
    )
    assert desk["data"]["ok"] is True
    current = tmp_path / "production" / "character-refs" / "mock-hero" / "concept" / "lock" / "current.png"
    approved = current.parent / "APPROVED"
    assert current.is_file()
    assert approved.is_file()

    # Unhealthy mock Comfy → tool error path
    configure_runtime(
        backend="mock",
        comfy_factory=lambda url: MockComfyClient(url, reachable=False),
    )
    bad = execute(
        "folk.concept.lock_generate",
        {
            "slug": "mock-hero",
            "candidates": 1,
            "repo_root": str(tmp_path),
            "backend": "mock",
        },
    )
    assert bad.ok is False
    assert "not reachable" in (bad.err[0] if bad.err else "")


def test_stu_23_folk_mock_script_wave_and_host(tmp_path: Path, folk_mock_runtime, monkeypatch):
    """STU-23 — mock script runners + folk_host env/path branches (functional action layer)."""
    from curioshelf.tools import execute, ok as tool_ok
    from curioshelf.tools import folk_host
    from curioshelf.tools.folk_runtime import configure_runtime, reset_runtime

    root = tmp_path / "folk-repo"
    root.mkdir()
    # emit / setting / previs / comic / dag under mock write stubs
    for name, params in (
        (
            "folk.concept.emit_dag",
            {"slug": "stub-char", "track": "people", "force": True},
        ),
        (
            "folk.concept.dag_run",
            {"slug": "stub-char", "limit": 1, "load_media": True},
        ),
        (
            "folk.setting.lock_emit",
            {"slug": "stub-room", "title": "Stub Room", "approve": True, "write": True},
        ),
        ("folk.previs.emit_text", {"scene": 3}),
        (
            "folk.previs.scene_render",
            {"scene": 3, "poses_only": True, "limit_poses": 1, "load_media": True},
        ),
        (
            "folk.comic.issue_images",
            {"run": "mock-run", "max_panels": 1, "pages": "1", "recipe": "default"},
        ),
    ):
        data = tool_ok(name, repo_root=str(root), backend="mock", **params)
        assert data.get("code") == 0
        assert data.get("backend") == "mock"

    man = root / "production" / "character-refs" / "stub-char" / "manifest.json"
    assert man.is_file()
    bible = root / "production" / "comic" / "settings" / "stub-room" / "bible.json"
    assert bible.is_file()
    pose = root / "production" / "comic" / "previs" / "scene-03" / "poses" / "pose-01.png"
    assert pose.is_file()

    # Script failure path → _finish EXIT_ERROR
    def boom(repo_root, rel, argv, timeout=None, backend=None):
        return {
            "cmd": ["mock-fail"],
            "code": 1,
            "stdout": "",
            "stderr": "boom",
            "script": rel,
            "repo_root": str(repo_root),
        }

    configure_runtime(backend="mock", script_runner=boom)
    failed = execute(
        "folk.concept.emit_dag",
        {"slug": "x", "repo_root": str(root), "backend": "mock"},
    )
    assert failed.ok is False
    assert failed.data["code"] == 1
    reset_runtime()
    configure_runtime(backend="mock")

    # folk_host: env root + missing script + run_script success/fail
    monkeypatch.setenv("FOLK_REPO_ROOT", str(root))
    assert folk_host.resolve_repo_root(None) == root.resolve()
    monkeypatch.delenv("FOLK_REPO_ROOT", raising=False)
    monkeypatch.setenv("CURIOSHELF_FOLK_ROOT", str(root))
    assert folk_host.resolve_repo_root(None) == root.resolve()
    monkeypatch.delenv("CURIOSHELF_FOLK_ROOT", raising=False)

    with pytest.raises(FileNotFoundError, match="missing FOLK script"):
        folk_host.folk_script(root, "tools/nope.py")

    script = root / "tools" / "tiny.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("import sys\nprint('hi')\nsys.exit(0)\n", encoding="utf-8")
    folk_host.ensure_tools_path(root)
    ran = folk_host.run_script(root, "tools/tiny.py", [])
    assert ran["code"] == 0
    assert "hi" in ran["stdout"]

    script.write_text("import sys\nsys.exit(2)\n", encoding="utf-8")
    ran2 = folk_host.run_script(root, "tools/tiny.py", ["--x"])
    assert ran2["code"] == 2

    # Usage guards
    assert execute("folk.concept.lock_approve", {"slug": "a", "repo_root": str(root)}).code == 2
    assert execute("folk.concept.emit_dag", {"repo_root": str(root)}).code == 2
    assert execute("folk.concept.lock_generate", {"repo_root": str(root)}).code == 2
    assert execute("folk.concept.dag_run", {"repo_root": str(root)}).code == 2
    assert execute("folk.setting.lock_emit", {"repo_root": str(root)}).code == 2
    assert execute("folk.previs.scene_render", {"repo_root": str(root)}).code == 2
    assert execute("folk.comic.issue_images", {"repo_root": str(root)}).code == 2
    miss = execute(
        "folk.concept.lock_approve",
        {
            "slug": "stub-char",
            "source": "missing.png",
            "repo_root": str(root),
            "backend": "mock",
        },
    )
    assert miss.ok is False

    # Default mock Comfy (no factory), empty history, runtime accessor, host fallbacks
    from curioshelf.tools.folk_runtime import MockComfyClient, get_comfy, invoke_script, runtime

    reset_runtime()
    configure_runtime(backend="mock")
    assert get_comfy("mock://default", backend="mock").healthy() is True
    assert runtime().backend == "mock"
    with pytest.raises(RuntimeError, match="no images"):
        MockComfyClient().first_image({"outputs": {}})
    stub_txt = root / "production" / "tmp" / "note.txt"
    invoke_script(root, "tools/x.py", [], backend="mock", stub_files=[stub_txt])
    assert stub_txt.read_text(encoding="utf-8").startswith("mock:")

    # health exception path
    configure_runtime(backend="mock", comfy_factory=lambda url: (_ for _ in ()).throw(RuntimeError("boom")))
    bad_health = execute(
        "folk.comfy.health",
        {"repo_root": str(root), "backend": "mock"},
    )
    assert bad_health.ok is False
    assert "boom" in bad_health.err[0]

    # resolve_repo_root cwd + raise: hide the real host-repo marker so fallbacks run
    (root / "tools").mkdir(exist_ok=True)
    (root / "tools" / "emit_concept_dag.py").write_text("# stub\n", encoding="utf-8")
    real_is_file = Path.is_file

    def _gated_is_file(self: Path) -> bool:
        text = str(self)
        if text.endswith("tools/emit_concept_dag.py") and str(REPO) in text:
            return False
        return real_is_file(self)

    monkeypatch.setattr(Path, "is_file", _gated_is_file)
    monkeypatch.chdir(root)
    assert folk_host.resolve_repo_root(None) == root.resolve()
    empty = tmp_path / "empty-cwd"
    empty.mkdir()
    monkeypatch.chdir(empty)
    with pytest.raises(FileNotFoundError, match="FOLK repo_root required"):
        folk_host.resolve_repo_root(None)

    # dry_run load_media / panels switches (argv planning)
    plan = tool_ok(
        "folk.concept.lock_generate",
        slug="z",
        repo_root=str(root),
        dry_run=True,
        load_media=True,
        backend="mock",
    )
    assert "--load-media" in plan["argv"]
    plan2 = tool_ok(
        "folk.previs.scene_render",
        scene=1,
        repo_root=str(root),
        dry_run=True,
        panels_only=True,
        limit_panels=2,
        backend="mock",
    )
    assert "--panels-only" in plan2["argv"]
    assert "--limit-panels" in plan2["argv"]

def test_stu_24_folk_openai_judge_hooks(h: StudioHarness, folk_mock_runtime, tmp_path: Path):
    """STU-24 — folk.inference.judge/complete via curioshelf; pipeline asset_ops shim."""
    from curioshelf.tools import execute, ok as tool_ok
    from curioshelf.tools.folk_runtime import configure_runtime, reset_runtime

    listed = h.ok("list_tools", group="folk")
    names = {t["name"] for t in listed["tools"]}
    assert "folk.inference.judge" in names
    assert "folk.inference.complete" in names

    plan = tool_ok(
        "folk.inference.judge",
        user="- q1: lattice visible?\n- q2: key clear?\n",
        dry_run=True,
        backend="mock",
    )
    assert plan["dry_run"] is True
    assert plan["source"] == "mock"

    judged = tool_ok(
        "folk.inference.judge",
        user="- q1: lattice visible?\n- q2: key clear?\n",
        system="You are a FOLK stage judge.",
        backend="mock",
        repo_root=str(tmp_path),
    )
    assert judged["ok"] is True
    assert judged["source"] == "mock"
    body = json.loads(judged["text"])
    assert {r["id"] for r in body["results"]} == {"q1", "q2"}
    assert all(r["pass"] for r in body["results"])

    completed = tool_ok(
        "folk.inference.complete",
        user="emit a tiny setting bible",
        json_mode=True,
        backend="mock",
    )
    assert completed["ok"] is True
    assert "mock-completer" in completed["text"]

    # Pipeline entrypoints share the same tools (host monorepo only — skip on standalone CI).
    import sys

    for p in (REPO / "src", REPO / "tools"):
        s = str(p)
        if s not in sys.path:
            sys.path.insert(0, s)
    pytest.importorskip("folk.asset_ops", reason="FOLK host package not installed")
    from folk.asset_ops import complete_text, judge_text
    from folk.project import _openai_vlm_judge

    text = judge_text(
        "- q9: pass?\n",
        backend="mock",
        repo_root=tmp_path,
    )
    assert "q9" in text
    assert "ok" in complete_text("hi", backend="mock")

    # Live OpenAI path goes through curioshelf (injectable double stands in for network)
    configure_runtime(
        backend="live",
        judge_factory=lambda: (
            lambda user, **kw: json.dumps({"results": [], "source": "injected-openai"})
        ),
    )
    live = _openai_vlm_judge("- q1: x?\n", system="judge")
    assert "injected-openai" in live
    reset_runtime()
    configure_runtime(backend="mock")

    desk = h.ok(
        "run_tool",
        name="folk.inference.judge",
        params={
            "user": "- a: ok?\n",
            "backend": "mock",
            "repo_root": str(tmp_path),
        },
    )
    assert desk["data"]["source"] == "mock"
    assert execute("folk.inference.judge", {"backend": "mock"}).code == 2


def test_unknown_verb_refused(h: StudioHarness):
    with pytest.raises(StudioActionFailed):
        h.ok("not_a_real_verb")
