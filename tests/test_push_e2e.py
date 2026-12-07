"""End to end: a real uvicorn process, the push client, token auth, blob upload, export."""

from __future__ import annotations

import hashlib
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

pytest.importorskip("uvicorn")
pytest.importorskip("fastapi")

from curioshelf.importfmt.__main__ import main as cli
from curioshelf.importfmt.push import PushError, push


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    root = tmp_path_factory.mktemp("srv") / "proj"
    port = _free_port()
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
            if proc.poll() is not None:
                raise RuntimeError(proc.stdout.read().decode()) from None
            time.sleep(0.1)
    else:
        proc.kill()
        raise RuntimeError("server did not start")
    tokfile = root.parent / "agent.token"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "curioshelf.web.server",
            "issue-token",
            "--project",
            str(root),
            "--out",
            str(tokfile),
        ],
        check=True,
        capture_output=True,
    )
    yield url, tokfile, root
    proc.terminate()
    proc.wait(10)


def _stream(tmp_path):
    (tmp_path / "a.png").write_bytes(b"alpha-bytes" * 50)
    (tmp_path / "b.png").write_bytes(b"beta-bytes" * 50)
    text = """spec: curioshelf-import/1
---
record: kind
id: thing
states: [still]
---
record: entity
id: a
kind: thing
---
record: entity
id: b
kind: thing
---
record: cell
entity: a
state: still
file: a.png
media: {width: 1, height: 1}
---
record: cell
entity: b
state: still
file: b.png
media: {width: 1, height: 1}
"""
    (tmp_path / "s.yaml").write_text(text)
    return text


def test_push_uploads_once_and_is_idempotent(server, tmp_path):
    url, tokfile, root = server
    text = _stream(tmp_path)
    token = tokfile.read_text().strip()
    r = push(text, base_dir=tmp_path, url=url, token=token)
    assert r["ok"], r
    assert (r["blobs"], r["uploaded"]) == (2, 2)
    digest = hashlib.sha256(b"alpha-bytes" * 50).hexdigest()
    assert (root / "media" / "cas" / digest[:2] / digest[2:4] / digest).is_file()
    again = push(text, base_dir=tmp_path, url=url, token=token)
    assert again["ok"] and again["uploaded"] == 0
    with urllib.request.urlopen(
        urllib.request.Request(
            url + "/api/v1/export", headers={"Authorization": f"Bearer {token}"}
        )
    ) as resp:
        out = resp.read().decode()
    assert "entity" in out and f"sha256:{digest}" in out


def test_push_needs_a_token_and_reports_validation_errors(server, tmp_path):
    url, tokfile, _ = server
    text = _stream(tmp_path)
    with pytest.raises(PushError, match="401"):
        push(text, base_dir=tmp_path, url=url, token="cs_agent_wrong")
    bad = text.replace("id: a\nkind: thing", "id: a\nkind: nope", 1)
    r = push(
        bad, base_dir=tmp_path, url=url, token=tokfile.read_text().strip(), dry_run=True
    )
    assert not r["ok"] and r["errors"]


def test_push_refuses_a_file_that_does_not_match_its_sha(server, tmp_path):
    url, tokfile, _ = server
    _stream(tmp_path)
    text = (
        "spec: curioshelf-import/1\n---\nrecord: cell\nentity: a\nstate: still\nfile: a.png\nsha256: sha256:"
        + "0" * 64
        + "\n"
    )
    with pytest.raises(PushError, match="does not match"):
        push(text, base_dir=tmp_path, url=url, token=tokfile.read_text().strip())


def test_cli_push(server, tmp_path, capsys):
    url, tokfile, _ = server
    _stream(tmp_path)
    rc = cli(
        ["push", str(tmp_path / "s.yaml"), "--url", url, "--token-file", str(tokfile)]
    )
    assert rc == 0 and '"ok": true' in capsys.readouterr().out
