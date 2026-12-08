"""Bearer-token auth, fixed-project mode and the issue-token CLI."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from curioshelf.host.tokens import DefaultTokenService
from curioshelf.web.app import create_app
from curioshelf.web.server import main as server_main
from curioshelf.web.session import reset_session

STREAM = "spec: curioshelf-import/1\n"


@pytest.fixture
def served(tmp_path, monkeypatch):
    for k in ("CURIOSHELF_PROJECT", "CURIOSHELF_AUTH", "CURIOSHELF_CREATE"):
        monkeypatch.delenv(k, raising=False)
    reset_session()
    root = tmp_path / "proj"
    app = create_app(root, create=True, auth="token")
    return TestClient(app), root


def _token(root, scopes=None):
    return DefaultTokenService().issue(
        project_root=root, principal="agent", scopes=scopes
    )["token"]


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_health_open_everything_else_needs_a_token(served):
    client, _ = served
    assert client.get("/api/v1/health").status_code == 200
    r = client.get("/api/v1/export")
    assert r.status_code == 401
    assert r.headers["www-authenticate"].startswith("Bearer")
    assert client.get("/api/v1/export", headers=_h("cs_agent_nope")).status_code == 401


def test_token_issued_by_another_process_is_accepted(served):
    client, root = served
    # the server has already seen (and cached) an empty token file; a later issue-token must still work
    assert client.get("/api/v1/export", headers=_h("x")).status_code == 401
    tok = _token(root)
    assert client.get("/api/v1/export", headers=_h(tok)).status_code == 200


def test_write_needs_project_scope_and_tools_needs_tools_scope(served):
    client, root = served
    ro = _token(root, ["export"])
    assert client.get("/api/v1/export", headers=_h(ro)).status_code == 200
    r = client.post("/api/v1/import", content=STREAM, headers=_h(ro))
    assert r.status_code == 403 and "project" in r.json()["detail"]
    r = client.post("/api/v1/tools/execute", json={}, headers=_h(ro))
    assert r.status_code == 403 and "tools" in r.json()["detail"]
    rw = _token(root, ["project"])
    assert (
        client.post("/api/v1/import", content=STREAM, headers=_h(rw)).status_code == 200
    )


def test_server_path_routes_are_locked_even_with_a_token(served):
    client, root = served
    tok = _token(root)
    for path in (
        "/project/open",
        "/project/create",
        "/project/close",
        "/sources/import",
        "/cms/media-add",
    ):
        r = client.post(f"/api/v1{path}", json={"path": "/etc"}, headers=_h(tok))
        assert r.status_code == 403, path
        assert "fixed project" in r.json()["detail"]


def test_locked_without_auth_still_blocks_path_routes(tmp_path, monkeypatch):
    monkeypatch.delenv("CURIOSHELF_PROJECT", raising=False)
    reset_session()
    client = TestClient(create_app(tmp_path / "p", create=True, auth="none"))
    assert client.post("/api/v1/project/open", json={"path": "/"}).status_code == 403
    assert client.get("/api/v1/export").status_code == 200


def test_environment_configures_the_factory(tmp_path, monkeypatch):
    reset_session()
    monkeypatch.setenv("CURIOSHELF_PROJECT", str(tmp_path / "envproj"))
    monkeypatch.setenv("CURIOSHELF_CREATE", "1")
    monkeypatch.setenv("CURIOSHELF_AUTH", "token")
    client = TestClient(create_app())
    assert client.get("/api/v1/export").status_code == 401


def test_token_auth_requires_a_project_and_existing_project_needs_create(tmp_path):
    reset_session()
    with pytest.raises(SystemExit, match="--project or --projects-root"):
        create_app(auth="token")
    with pytest.raises(SystemExit, match="--create"):
        create_app(tmp_path / "missing", auth="none")


def test_unfixed_server_is_unchanged(monkeypatch):
    for k in ("CURIOSHELF_PROJECT", "CURIOSHELF_AUTH"):
        monkeypatch.delenv(k, raising=False)
    reset_session()
    client = TestClient(create_app())
    assert client.get("/api/v1/health").status_code == 200


def test_issue_token_cli(served, tmp_path, capsys):
    client, root = served
    out = tmp_path / "agent.token"
    server_main(
        [
            "issue-token",
            "--project",
            str(root),
            "--out",
            str(out),
            "--scopes",
            "project",
        ]
    )
    tok = out.read_text().strip()
    assert tok.startswith("cs_agent_") and (out.stat().st_mode & 0o777) == 0o600
    assert tok not in capsys.readouterr().out
    assert (
        client.post("/api/v1/import", content=STREAM, headers=_h(tok)).status_code
        == 200
    )
    server_main(["issue-token", "--project", str(root), "--principal", "ci"])
    assert capsys.readouterr().out.strip().startswith("cs_ci_")


def test_refuses_open_listener_without_auth():
    with pytest.raises(SystemExit, match="without authentication"):
        server_main(["--host", "0.0.0.0", "--auth", "none"])
    with pytest.raises(SystemExit, match="needs --project"):
        server_main(["--auth", "token"])


def test_catalogue_survives_a_restart(tmp_path, monkeypatch):
    for k in ("CURIOSHELF_PROJECT", "CURIOSHELF_AUTH"):
        monkeypatch.delenv(k, raising=False)
    root = tmp_path / "p"
    stream = (
        "spec: curioshelf-import/1\n---\nrecord: kind\nid: thing\nstates: [still]\n"
        "---\nrecord: entity\nid: a\nkind: thing\n"
    )
    reset_session()
    first = TestClient(create_app(root, create=True, auth="none"))
    assert first.post("/api/v1/import", content=stream).status_code == 200
    reset_session()  # a new process
    second = TestClient(create_app(root, auth="none"))
    assert "id: a" in second.get("/api/v1/export").text
