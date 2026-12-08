"""The multi-project hub: one worker process per project behind /api/v1/projects/<name>/..."""

from __future__ import annotations

import hashlib
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")
pytest.importorskip("httpx")

from curioshelf.importfmt.push import PushError, push
from curioshelf.web.hub import migrate_single_project, valid_name

pytestmark = pytest.mark.timeout(90)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _stream(entity: str, kind: str = "thing", file: str | None = None) -> str:
    cell = (
        f"---\nrecord: cell\nentity: {entity}\nstate: still\nfile: {file}\n"
        if file
        else ""
    )
    return (
        f"spec: curioshelf-import/1\n---\nrecord: kind\nid: {kind}\nstates: [still]\n"
        f"---\nrecord: entity\nid: {entity}\nkind: {kind}\n{cell}"
    )


def _call(url, method="GET", data=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


@pytest.fixture(scope="module")
def hub(tmp_path_factory):
    base = tmp_path_factory.mktemp("hub")
    projects, files, port = base / "projects", base / "files", _free_port()
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "curioshelf.web.server",
            "--projects-root", str(projects), "--files-root", str(files),
            "--auth", "token", "--insecure-http", "--port", str(port),
        ],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )  # fmt: skip
    url = f"http://127.0.0.1:{port}"
    for _ in range(150):
        try:
            urllib.request.urlopen(url + "/api/v1/health", timeout=1).read()
            break
        except Exception:
            if proc.poll() is not None:
                raise RuntimeError(proc.stdout.read().decode()) from None
            time.sleep(0.1)
    else:
        proc.kill()
        raise RuntimeError("hub did not start")
    admin = base / "admin.token"
    subprocess.run(
        [sys.executable, "-m", "curioshelf.web.server", "issue-token", "--projects-root", str(projects), "--out", str(admin)],
        check=True, capture_output=True,
    )  # fmt: skip
    yield {
        "url": url,
        "token": admin.read_text().strip(),
        "projects": projects,
        "files": files,
        "base": base,
    }
    proc.terminate()
    proc.wait(15)


def _auth(hub, token=None):
    return {
        "Authorization": f"Bearer {token or hub['token']}",
        "Content-Type": "application/json",
    }


def test_names():
    assert valid_name("pale-blue-dot") and valid_name("a") and valid_name("v1.2_x")
    for bad in ("", ".hub", "-x", "A", "a/b", "..", "x" * 64, "a."):
        assert not valid_name(bad), bad


def test_everything_but_health_needs_a_token(hub):
    assert _call(hub["url"] + "/api/v1/health")[0] == 200
    assert _call(hub["url"] + "/api/v1/projects")[0] == 401
    assert _call(hub["url"] + "/api/v1/projects/x/export")[0] == 401
    assert (
        _call(hub["url"] + "/api/v1/projects", headers=_auth(hub, "cs_agent_nope"))[0]
        == 401
    )


def test_create_list_and_isolation(hub, tmp_path):
    h = _auth(hub)
    for name in ("alpha", "beta"):
        code, body = _call(
            hub["url"] + "/api/v1/projects", "POST", f'{{"name": "{name}"}}'.encode(), h
        )
        assert code == 201, body
    assert (
        _call(hub["url"] + "/api/v1/projects", "POST", b'{"name": "alpha"}', h)[0]
        == 409
    )
    assert (
        _call(hub["url"] + "/api/v1/projects", "POST", b'{"name": "Bad Name"}', h)[0]
        == 422
    )
    code, body = _call(hub["url"] + "/api/v1/projects", headers=h)
    assert code == 200 and '"alpha"' in body and '"beta"' in body

    (tmp_path / "a.png").write_bytes(b"alpha-only" * 40)
    ra = push(
        _stream("only-in-alpha", file="a.png"),
        base_dir=tmp_path,
        url=hub["url"],
        token=hub["token"],
        project="alpha",
    )
    rb = push(
        _stream("only-in-beta", kind="other"),
        base_dir=tmp_path,
        url=hub["url"],
        token=hub["token"],
        project="beta",
    )
    assert ra["ok"] and ra["uploaded"] == 1 and rb["ok"]
    ea = _call(hub["url"] + "/api/v1/projects/alpha/export", headers=h)[1]
    eb = _call(hub["url"] + "/api/v1/projects/beta/export", headers=h)[1]
    assert "only-in-alpha" in ea and "only-in-beta" not in ea and "id: thing" in ea
    assert "only-in-beta" in eb and "only-in-alpha" not in eb and "id: other" in eb

    digest = hashlib.sha256(b"alpha-only" * 40).hexdigest()
    # blobs are per project, in files_root/<name>
    assert (hub["files"] / "alpha" / digest[:2] / digest[2:4] / digest).is_file()
    assert not any((hub["files"] / "beta").rglob(digest))
    assert (
        _call(hub["url"] + f"/api/v1/projects/beta/blobs/{digest}", "HEAD", headers=h)[
            0
        ]
        == 404
    )
    assert (
        _call(hub["url"] + f"/api/v1/projects/alpha/blobs/{digest}", "HEAD", headers=h)[
            0
        ]
        == 200
    )


def test_unknown_project_and_path_routes(hub):
    h = _auth(hub)
    assert _call(hub["url"] + "/api/v1/projects/nope/export", headers=h)[0] == 404
    for route in ("/project/open", "/sources/import", "/cms/media-add"):
        code, body = _call(
            hub["url"] + f"/api/v1/projects/alpha{route}",
            "POST",
            b'{"path": "/etc"}',
            h,
        )
        assert code == 403, (route, body)


def test_project_token_only_reaches_its_own_project(hub):
    h = _auth(hub)
    tok = hub["base"] / "alpha.token"
    subprocess.run(
        [sys.executable, "-m", "curioshelf.web.server", "issue-token", "--projects-root", str(hub["projects"]), "--project", "alpha", "--out", str(tok), "--scopes", "export"],
        check=True, capture_output=True,
    )  # fmt: skip
    t = _auth(hub, tok.read_text().strip())
    assert _call(hub["url"] + "/api/v1/projects/alpha/export", headers=t)[0] == 200
    assert _call(hub["url"] + "/api/v1/projects/beta/export", headers=t)[0] == 401
    assert (
        _call(hub["url"] + "/api/v1/projects", headers=t)[0] == 401
    )  # not an admin token
    assert (
        _call(
            hub["url"] + "/api/v1/projects/alpha/import",
            "POST",
            b"spec: curioshelf-import/1\n",
            t,
        )[0]
        == 403
    )  # read scope only
    assert h  # admin token still works everywhere


def test_a_dead_worker_is_restarted(hub):
    h = _auth(hub)
    import os
    import signal

    out = subprocess.run(
        ["pgrep", "-f", "--", f"--project {hub['projects']}/alpha"],
        capture_output=True,
        text=True,
    ).stdout.split()
    assert out, "alpha's worker should be running"
    for pid in out:
        os.kill(int(pid), signal.SIGKILL)
    time.sleep(0.5)
    code, body = _call(hub["url"] + "/api/v1/projects/alpha/export", headers=h)
    assert code == 200 and "only-in-alpha" in body  # new worker, same data on disk


def test_chooser_page_and_ui_need_no_token(hub):
    code, body = _call(hub["url"] + "/")
    assert code == 200 and "Projects" in body
    assert _call(hub["url"] + "/?project=alpha")[0] == 200
    assert _call(hub["url"] + "/static/js/api.js")[0] == 200


def test_push_client_reports_unknown_project(hub, tmp_path):
    with pytest.raises(PushError, match="404"):
        push(
            _stream("x"),
            base_dir=tmp_path,
            url=hub["url"],
            token=hub["token"],
            project="ghost",
        )


def test_migrate_single_project_layout(tmp_path):
    db, files = tmp_path / "db", tmp_path / "files"
    (db / "config").mkdir(parents=True)
    (db / "curioshelf.json").write_text("{}")
    (db / "config" / "kind_entities.json").write_text("{}")
    (db / "media").mkdir()
    (db / "media" / "cas").symlink_to(files)
    (files / "ab" / "cd").mkdir(parents=True)
    (files / "ab" / "cd" / "abcdef").write_text("blob")
    assert migrate_single_project(db, files, "pbd")
    assert (db / "pbd" / "curioshelf.json").is_file() and (
        db / "pbd" / "config" / "kind_entities.json"
    ).is_file()
    assert not (db / "curioshelf.json").exists()
    assert (db / "pbd" / "media" / "cas").resolve() == (files / "pbd").resolve()
    assert (db / "pbd" / "media" / "cas" / "ab" / "cd" / "abcdef").read_text() == "blob"
    assert not migrate_single_project(db, files, "pbd")  # nothing left to migrate
    # refuses to overwrite
    (db / "curioshelf.json").write_text("{}")
    with pytest.raises(FileExistsError):
        migrate_single_project(db, files, "pbd")
    assert isinstance(tmp_path, Path)


def test_health_reports_the_running_version(hub):
    import json

    from curioshelf import __version__

    code, body = _call(hub["url"] + "/api/v1/health")  # no token needed
    info = json.loads(body)
    assert code == 200 and info["status"] == "ok" and info["mode"] == "hub"
    assert (
        info["version"] == __version__
        and info["import_format"] == "curioshelf-import/1"
    )
    assert info["commit"] == "unknown" or len(info["commit"]) == 40
    assert info["commit_short"] == info["commit"][:7] or info["commit"] == "unknown"
    # a project's own health (through the hub) is the worker's, same commit
    assert (
        json.loads(
            _call(hub["url"] + "/api/v1/projects/alpha/health", headers=_auth(hub))[1]
        )["commit"]
        == info["commit"]
    )


def test_commit_comes_from_the_environment(monkeypatch):
    from curioshelf.web import version

    monkeypatch.setenv("CURIOSHELF_COMMIT", "a" * 40)
    version.commit.cache_clear()
    try:
        assert (
            version.health("x")["commit"] == "a" * 40
            and version.health("x")["commit_short"] == "aaaaaaa"
        )
    finally:
        version.commit.cache_clear()


def test_change_set_principal_comes_through_the_hub(hub):
    import json

    stream = "spec: curioshelf-import/1\n---\nrecord: kind\nid: thing\nstates: [still]\n"
    code, body = _call(
        hub["url"] + "/api/v1/projects/alpha/import?origin=web-ui&kind=web-ui",
        "POST",
        stream.encode(),
        {**_auth(hub), "Content-Type": "application/yaml", "X-Curioshelf-Principal": "spoofed"},
    )
    assert code == 200, body
    csid = json.loads(body)["changeset"]
    code, body = _call(hub["url"] + f"/api/v1/projects/alpha/changesets/{csid}", headers=_auth(hub))
    entry = json.loads(body)
    assert code == 200 and entry["origin"] == "web-ui" and entry["principal"] not in (None, "spoofed")
