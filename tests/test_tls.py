"""Self-signed certificates, https serving, and the push client's certificate checks."""

from __future__ import annotations

import socket
import ssl
import subprocess
import sys
import time
import urllib.request

import pytest

pytest.importorskip("cryptography")
pytest.importorskip("uvicorn")
pytest.importorskip("fastapi")

from curioshelf.importfmt.push import Client, PushError, push
from curioshelf.web.server import main as server_main
from curioshelf.web.tls import ensure_self_signed

STREAM = "spec: curioshelf-import/1\n"


def test_self_signed_is_reused_and_regenerated_for_new_names(tmp_path):
    a = ensure_self_signed(tmp_path, ["localhost", "127.0.0.1"])
    assert a.generated and a.key.stat().st_mode & 0o777 == 0o600
    again = ensure_self_signed(tmp_path, ["localhost"])
    assert not again.generated and again.fingerprint == a.fingerprint
    wider = ensure_self_signed(tmp_path, ["localhost", "curio.example.org"])
    assert wider.generated and wider.fingerprint != a.fingerprint


def test_tokens_over_plain_http_to_a_remote_host_are_refused_by_the_client():
    with pytest.raises(PushError, match="plain http"):
        Client("http://curio.example.org:8787", "tok")
    Client("http://127.0.0.1:8787", "tok")  # loopback is fine
    Client("https://curio.example.org", "tok")


def test_server_refuses_remote_token_auth_without_tls(tmp_path):
    with pytest.raises(SystemExit, match="clear text"):
        server_main(
            ["--project", str(tmp_path / "p"), "--host", "0.0.0.0", "--auth", "token"]
        )
    with pytest.raises(SystemExit, match="either"):
        server_main(
            [
                "--project",
                str(tmp_path / "p"),
                "--tls-self-signed",
                "--tls-cert",
                "x",
                "--tls-key",
                "y",
            ]
        )
    with pytest.raises(SystemExit, match="go together"):
        server_main(["--tls-cert", "x"])


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_https_end_to_end_with_a_self_signed_certificate(tmp_path):
    root, port = tmp_path / "proj", _free_port()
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
            "--tls-self-signed",
            "--port",
            str(port),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    cert = root / "config" / "tls" / "server.crt"
    url = f"https://localhost:{port}"
    try:
        ctx = ssl.create_default_context()
        for _ in range(100):
            try:
                urllib.request.urlopen(
                    url + "/api/v1/health",
                    timeout=1,
                    context=ssl.create_default_context(cafile=str(cert)),
                ).read()
                break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError("https server did not start")
        # plain http to the https port is not served
        with pytest.raises(Exception):  # noqa: B017
            urllib.request.urlopen(f"http://localhost:{port}/api/v1/health", timeout=2)
        # without the certificate the default trust store rejects it
        with pytest.raises(PushError, match="cafile"):
            push(STREAM, base_dir=tmp_path, url=url, token="x")
        assert ctx is not None
        tok = tmp_path / "tok"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "curioshelf.web.server",
                "issue-token",
                "--project",
                str(root),
                "--out",
                str(tok),
            ],
            check=True,
            capture_output=True,
        )
        report = push(
            STREAM,
            base_dir=tmp_path,
            url=url,
            token=tok.read_text().strip(),
            cafile=cert,
        )
        assert report["ok"]
    finally:
        proc.terminate()
        proc.wait(10)
