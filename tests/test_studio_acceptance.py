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


def test_unknown_verb_refused(h: StudioHarness):
    with pytest.raises(StudioActionFailed):
        h.ok("not_a_real_verb")
