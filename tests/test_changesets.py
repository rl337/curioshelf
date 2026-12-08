"""Change sets: every committed import has an id, an origin, a principal, and stamps the cells it changed."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

pytest.importorskip("uvicorn")
pytest.importorskip("fastapi")

from curioshelf.importfmt import import_stream
from curioshelf.importfmt.push import push

pytestmark = pytest.mark.timeout(60)

STREAM = """spec: curioshelf-import/1
---
record: kind
id: thing
states: [still]
---
record: entity
id: a
kind: thing
---
record: cell
entity: a
state: still
digest: sha256:{digest}
"""


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    root = tmp_path_factory.mktemp("cs") / "proj"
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
            "token",
            "--port",
            str(port),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "/api/v1/health", timeout=1).read()
            break
        except Exception:
            time.sleep(0.1)
    tok = root.parent / "t"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "curioshelf.web.server",
            "issue-token",
            "--project",
            str(root),
            "--principal",
            "ci",
            "--out",
            str(tok),
        ],
        check=True,
        capture_output=True,
    )
    yield url, tok.read_text().strip(), root
    proc.terminate()
    proc.wait(10)


def _get(url, token, path):
    req = urllib.request.Request(
        url + path, headers={"Authorization": f"Bearer {token}"}
    )
    return json.loads(urllib.request.urlopen(req).read())


def _stream_for(tmp_path, data: bytes) -> str:
    import hashlib

    return STREAM.format(digest=hashlib.sha256(data).hexdigest())


def test_import_becomes_a_change_set_with_origin_and_principal(server, tmp_path):
    url, token, root = server
    (tmp_path / "x.bin").write_bytes(b"one")
    text = _stream_for(tmp_path, b"one").replace(
        "digest: sha256:" + __import__("hashlib").sha256(b"one").hexdigest(),
        "file: x.bin",
    )
    r = push(
        text,
        base_dir=tmp_path,
        url=url,
        token=token,
        origin="nightly-pipeline",
        kind="pipeline",
        run_id="build-481",
        note="first",
    )
    assert r["ok"] and r["changeset"].startswith("cs-")
    entry = _get(url, token, "/api/v1/changesets/" + r["changeset"])
    assert (entry["origin"], entry["kind"], entry["run_id"], entry["principal"]) == (
        "nightly-pipeline",
        "pipeline",
        "build-481",
        "ci",
    )
    assert {c["key"] for c in entry["changes"]} == {"thing", "a", "a/still"}
    # the same push again changes nothing: a change set is still recorded, with no changes, and the cell keeps its stamp
    r2 = push(
        text,
        base_dir=tmp_path,
        url=url,
        token=token,
        origin="nightly-pipeline",
        kind="pipeline",
        run_id="build-482",
    )
    assert r2["changeset"] != r["changeset"] and r2["changes"] == []
    exported = (
        urllib.request.urlopen(
            urllib.request.Request(
                url + "/api/v1/export", headers={"Authorization": f"Bearer {token}"}
            )
        )
        .read()
        .decode()
    )
    assert (
        "changeset" not in exported
    )  # stamps do not leak into the stream, so round trips stay byte-stable


def test_list_filters_and_unspecified_origin(server, tmp_path):
    url, token, _ = server
    (tmp_path / "y.bin").write_bytes(b"two")
    text = _stream_for(tmp_path, b"two").replace(
        "digest: sha256:" + __import__("hashlib").sha256(b"two").hexdigest(),
        "file: y.bin",
    )
    r = push(text, base_dir=tmp_path, url=url, token=token)
    assert (
        _get(url, token, "/api/v1/changesets/" + r["changeset"])["origin"]
        == "unspecified"
    )
    rows = _get(url, token, "/api/v1/changesets?origin=nightly-pipeline")["changesets"]
    assert (
        rows
        and all(e["origin"] == "nightly-pipeline" for e in rows)
        and "changes" not in rows[0]
    )
    assert (
        _get(url, token, "/api/v1/changesets?run_id=build-481")["changesets"][0][
            "run_id"
        ]
        == "build-481"
    )
    assert _get(url, token, "/api/v1/changesets?principal=nobody")["changesets"] == []


def test_dry_run_records_nothing_and_bad_origin_is_rejected(server, tmp_path):
    url, token, _ = server
    (tmp_path / "z.bin").write_bytes(b"three")
    text = _stream_for(tmp_path, b"three").replace(
        "digest: sha256:" + __import__("hashlib").sha256(b"three").hexdigest(),
        "file: z.bin",
    )
    before = len(_get(url, token, "/api/v1/changesets?limit=1000")["changesets"])
    r = push(text, base_dir=tmp_path, url=url, token=token, dry_run=True, origin="x")
    assert r["changeset"] is None
    assert (
        len(_get(url, token, "/api/v1/changesets?limit=1000")["changesets"]) == before
    )
    with pytest.raises(Exception, match="400|origin"):
        push(text, base_dir=tmp_path, url=url, token=token, origin="bad\nvalue")


def test_a_client_cannot_claim_a_principal(server, tmp_path):
    url, token, _ = server
    (tmp_path / "w.bin").write_bytes(b"four")
    text = _stream_for(tmp_path, b"four").replace(
        "digest: sha256:" + __import__("hashlib").sha256(b"four").hexdigest(),
        "file: w.bin",
    )
    r = push(text, base_dir=tmp_path, url=url, token=token, origin="spoof-test")
    body = urllib.request.Request(
        url + "/api/v1/changesets/" + r["changeset"],
        headers={"Authorization": f"Bearer {token}", "X-Curioshelf-Principal": "root"},
    )
    assert json.loads(urllib.request.urlopen(body).read())["principal"] == "ci"


def test_cells_are_stamped_only_when_they_change(tmp_path):
    import hashlib

    (tmp_path / "media" / "cas").mkdir(parents=True)
    from curioshelf.assets.cas import FilesystemCas

    cas = FilesystemCas(tmp_path / "media" / "cas")
    d1 = cas.put(b"v1")
    d2 = cas.put(b"v2")
    r1 = import_stream(
        STREAM.format(
            digest=d1 if isinstance(d1, str) else hashlib.sha256(b"v1").hexdigest()
        ),
        project_root=tmp_path,
        changeset="cs-1",
    )
    assert r1.ok, r1.errors
    r2 = import_stream(
        STREAM.format(digest=hashlib.sha256(b"v1").hexdigest()),
        project_root=tmp_path,
        changeset="cs-2",
    )
    assert r2.changes == []
    r3 = import_stream(
        STREAM.format(digest=hashlib.sha256(b"v2").hexdigest()),
        project_root=tmp_path,
        changeset="cs-3",
    )
    assert [c["key"] for c in r3.changes] == ["a/still"]
    from curioshelf.project_kinds import read_project_kinds

    assert (
        read_project_kinds(tmp_path).entities["a"].states["still"]["changeset"]
        == "cs-3"
    )
