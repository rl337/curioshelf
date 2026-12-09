"""The project's catalogue lives in its own sqlite universe; a hosted server shows only that."""

from __future__ import annotations

import hashlib
import json
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

from curioshelf.kinds import sqlite_store as sq
from curioshelf.project_kinds import (
    KindEntity,
    ProjectKinds,
    _write_json_catalogue,
    read_project_kinds,
    write_project_kinds,
)

pytestmark = pytest.mark.timeout(60)


def _kinds(digest="a" * 64) -> ProjectKinds:
    k = ProjectKinds()
    k.register_templates(
        {"thing": {"id": "thing", "label": "Thing", "required_states": ["still"]}}
    )
    k.entities["a"] = KindEntity(
        "a",
        "thing",
        "A",
        "rendered",
        {"x": 1},
        {"still": {"sha256": digest, "measurement": {"width": 4}}},
    )
    k.entities["b"] = KindEntity("b", "thing", "B", "placeholder", {}, {"still": None})
    return k


def test_round_trip_and_c23s_projection(tmp_path):
    proj = tmp_path / "my proj"
    proj.mkdir()
    write_project_kinds(proj, _kinds())
    assert sq.list_universes(proj) == ["my-proj"]
    back = read_project_kinds(proj)
    assert back.entities["a"].states["still"]["sha256"] == "a" * 64
    assert back.templates["thing"].label == "Thing" and back.entities["a"].metadata == {
        "x": 1
    }
    con = sqlite3.connect(sq.db_path(proj))
    assert con.execute(
        "select kind, display_name from entities where entity_id='a'"
    ).fetchone() == ("thing", "A")
    assert con.execute("select count(*) from cells").fetchone()[0] == 2
    assert con.execute("select blob_hash from artifacts").fetchall() == [("a" * 64,)]
    # a second save replaces, it does not pile up
    write_project_kinds(proj, _kinds("b" * 64))
    assert con.execute("select count(*) from artifacts").fetchone()[0] == 1
    assert read_project_kinds(proj).entities["a"].states["still"]["sha256"] == "b" * 64


def test_legacy_json_is_migrated_once(tmp_path):
    _write_json_catalogue(tmp_path, _kinds())
    assert not sq.has_catalogue(tmp_path)
    got = read_project_kinds(tmp_path)  # first read migrates
    assert got.entities["a"].name == "A" and sq.has_catalogue(tmp_path)
    assert not (tmp_path / "config" / "kind_entities.json").exists()
    assert (tmp_path / "config" / "kind_entities.json.migrated").exists()
    assert read_project_kinds(tmp_path).entities["b"].states == {"still": None}


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    root = tmp_path_factory.mktemp("cat") / "proj"
    port = _port()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "curioshelf.web.server",
            "--project",
            str(root),
            "--create",
            "--auth",
            "none",
            "--port",
            str(port),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}/api/v1"
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "/health", timeout=1).read()
            break
        except Exception:
            time.sleep(0.1)
    yield url, root
    proc.terminate()
    proc.wait(10)


def _call(url, method="GET", body=None, headers=None):
    data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
    h = {"Content-Type": "application/json"} if isinstance(body, (dict, list)) else {}
    req = urllib.request.Request(
        url, data=data, method=method, headers={**h, **(headers or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2 2"><path d="M0 0h2v2z"/></svg>'


def _put_stream(url):
    dg = hashlib.sha256(SVG).hexdigest()
    assert (
        _call(
            f"{url}/blobs/{dg}",
            "PUT",
            SVG,
            {"Content-Type": "application/octet-stream"},
        )[0]
        == 200
    )
    stream = f"spec: curioshelf-import/1\n---\nrecord: kind\nid: thing\nstates: [vector]\n---\nrecord: entity\nid: a\nkind: thing\n---\nrecord: cell\nentity: a\nstate: vector\ndigest: sha256:{dg}\n"
    code, body, _ = _call(
        f"{url}/import?origin=t",
        "POST",
        stream.encode(),
        {"Content-Type": "application/yaml"},
    )
    assert code == 200, body
    return dg


def test_catalogue_universe_and_blob_type(server):
    url, root = server
    dg = _put_stream(url)
    cat = json.loads(_call(f"{url}/catalogue")[1])
    assert (
        cat["kinds"][0]["id"] == "thing"
        and cat["entities"][0]["cells"]["vector"]["sha256"] == dg
    )
    assert (root / "c23s" / "universes").is_dir()
    # a hosted server lists only its own sqlite universes and ignores a client-supplied path
    u = json.loads(_call(f"{url}/cms/universes?repo_root=/etc")[1])
    assert u["universes"] == ["proj"] and "/etc" not in json.dumps(u)
    code, body, headers = _call(f"{url}/blobs/{dg}")
    assert code == 200 and headers["Content-Type"].startswith("image/svg+xml")
    assert "sandbox" in headers["Content-Security-Policy"]


def test_hosted_server_refuses_path_taking_verbs(server):
    url, _ = server
    for verb, params in (
        ("open_project", {"path": "/tmp"}),
        ("create_project", {"name": "x", "path": "/tmp/x"}),
        ("import_manifest", {"path": "/etc/passwd"}),
        ("run_tool", {"name": "x"}),
    ):
        code, *_ = _call(f"{url}/studio/do", "POST", {"verb": verb, "params": params})
        assert code == 403, verb
    for path in ("/cms/execute", "/cms/open-run"):
        assert _call(f"{url}{path}", "POST", {"name": "x", "run_id": "x"})[0] == 403
    code, *_ = _call(
        f"{url}/studio/do",
        "POST",
        {"verb": "open_universe", "params": {"universe": "../../etc"}},
    )
    assert code == 404


def test_closing_a_universe_does_not_lose_the_catalogue(server):
    url, _ = server
    _put_stream(url)
    assert (
        _call(
            f"{url}/studio/do",
            "POST",
            {"verb": "open_universe", "params": {"universe": "proj"}},
        )[0]
        == 200
    )
    assert (
        _call(f"{url}/studio/do", "POST", {"verb": "close_universe", "params": {}})[0]
        == 200
    )
    # an import after the view was closed must merge into the catalogue, not replace it with an empty one
    stream = "spec: curioshelf-import/1\n---\nrecord: entity\nid: b\nkind: thing\n"
    assert (
        _call(
            f"{url}/import",
            "POST",
            stream.encode(),
            {"Content-Type": "application/yaml"},
        )[0]
        == 200
    )
    ids = {e["id"] for e in json.loads(_call(f"{url}/catalogue")[1])["entities"]}
    assert ids == {"a", "b"}
