"""Instrumentable REST API tests (shared surface with the browser UI)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from curioshelf.web.app import create_app
from curioshelf.web.session import reset_session


@pytest.fixture()
def client(tmp_path: Path):
    reset_session()
    session = reset_session()
    session.default_projects_root = tmp_path / "projects"
    session.default_projects_root.mkdir(parents=True, exist_ok=True)
    return TestClient(create_app())


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_project_and_assets_roundtrip(client, tmp_path: Path):
    # create
    r = client.post(
        "/api/v1/project/create",
        json={"name": "demo", "path": str(tmp_path / "demo"), "mode": "both"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["project"]["loaded"] is True
    assert (tmp_path / "demo" / "curioshelf.json").is_file()

    # template + object
    r = client.post(
        "/api/v1/templates",
        json={"name": "character", "required_views": ["front", "back"]},
    )
    assert r.status_code == 200
    r = client.post(
        "/api/v1/objects",
        json={"name": "Crow", "template_name": "character"},
    )
    assert r.status_code == 200
    objs = r.json()["objects"]
    assert len(objs) == 1
    assert objs[0]["missing_views"] == ["front", "back"]

    # import source (empty png via pillow)
    from PIL import Image

    img = tmp_path / "sheet.png"
    Image.new("RGB", (64, 64), color=(20, 80, 60)).save(img)
    r = client.post("/api/v1/sources/import", json={"file_path": str(img)})
    assert r.status_code == 200
    sources = r.json()["sources"]
    assert len(sources) == 1

    # slice for front view
    oid = objs[0]["id"]
    sid = sources[0]["id"]
    r = client.post(
        "/api/v1/objects/slices",
        json={
            "object_id": oid,
            "view_name": "front",
            "source_id": sid,
            "x": 0,
            "y": 0,
            "width": 32,
            "height": 32,
        },
    )
    assert r.status_code == 200
    crow = r.json()["objects"][0]
    assert crow["missing_views"] == ["back"]
    assert crow["completeness"]["front"] is True


def test_cms_ops_list(client):
    r = client.get("/api/v1/cms/ops")
    assert r.status_code == 200
    names = {o["name"] for o in r.json()["ops"]}
    assert "refs" in names
    assert "media-add" in names
    assert "ingest" in names


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "CurioShelf" in r.text
    assert 'data-testid="studio"' in r.text
    assert 'data-testid="tool-structure"' in r.text
    assert 'data-testid="tool-runs"' in r.text
    assert 'data-testid="pane-structure"' in r.text
    assert 'data-testid="pane-list"' in r.text
    assert 'data-testid="pane-document"' in r.text


def test_cms_graph_browse_requires_open(client):
    r = client.get("/api/v1/cms/entities")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert body["entities"] == []

    r = client.get("/api/v1/cms/runs", params={"repo_root": "/tmp"})
    assert r.status_code == 200
    assert "runs" in r.json()
