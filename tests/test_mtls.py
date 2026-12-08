"""Mutual TLS: a throwaway CA, a server that demands client certificates, and an allow list of common names."""

from __future__ import annotations

import datetime as dt
import socket
import ssl
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("cryptography")
pytest.importorskip("uvicorn")
pytest.importorskip("fastapi")

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from curioshelf.importfmt.push import PushError, push
from curioshelf.web.server import main as server_main

STREAM = "spec: curioshelf-import/1\n"


def _key():
    return ec.generate_private_key(ec.SECP256R1())


def _pem_key(k) -> bytes:
    return k.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _issue(ca_key, ca_cert, cn, *, server=False, ca=False):
    key = _key()
    now = dt.datetime.now(dt.timezone.utc)
    b = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
        .issuer_name(
            ca_cert.subject
            if ca_cert
            else x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
        )
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(
            x509.BasicConstraints(ca=ca, path_length=None),
            critical=True,
        )
    )
    if server:
        b = b.add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName("localhost"),
                    x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1")),
                ]
            ),
            critical=False,
        ).add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
    elif not ca:
        b = b.add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False
        )
    cert = b.sign(ca_key or key, hashes.SHA256())
    return key, cert


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    d = tmp_path_factory.mktemp("pki")
    ca_key, ca = _issue(None, None, "test-root", ca=True)
    pem = lambda c: c.public_bytes(serialization.Encoding.PEM)  # noqa: E731
    (d / "ca.crt").write_bytes(pem(ca))
    k, c = _issue(ca_key, ca, "curioshelf", server=True)
    (d / "server.crt").write_bytes(pem(c))
    (d / "server.key").write_bytes(_pem_key(k))
    for name in ("curioshelf-client", "someone-else"):
        k, c = _issue(ca_key, ca, name)
        (d / f"{name}.pem").write_bytes(pem(c) + _pem_key(k))
    # a client signed by a different CA
    other_key, other = _issue(None, None, "other-root", ca=True)
    k, c = _issue(other_key, other, "curioshelf-client")
    (d / "rogue.pem").write_bytes(pem(c) + _pem_key(k))
    return d


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory, pki):
    root, port = tmp_path_factory.mktemp("srv") / "proj", _free_port()
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "curioshelf.web.server",
            "--project", str(root), "--create", "--auth", "mtls",
            "--tls-cert", str(pki / "server.crt"), "--tls-key", str(pki / "server.key"),
            "--tls-client-ca", str(pki / "ca.crt"), "--tls-allow-cn", "curioshelf-client",
            "--port", str(port),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )  # fmt: skip
    url = f"https://127.0.0.1:{port}"
    ctx = ssl.create_default_context(cafile=str(pki / "ca.crt"))
    ctx.load_cert_chain(str(pki / "curioshelf-client.pem"))
    for _ in range(100):
        try:
            urllib.request.urlopen(
                url + "/api/v1/health", timeout=1, context=ctx
            ).read()
            break
        except Exception:
            if proc.poll() is not None:
                raise RuntimeError(proc.stdout.read().decode()) from None
            time.sleep(0.1)
    else:
        proc.kill()
        raise RuntimeError("server did not start")
    yield url
    proc.terminate()
    proc.wait(10)


def test_allowed_client_certificate_works_without_any_token(server, pki, tmp_path):
    r = push(
        STREAM,
        base_dir=tmp_path,
        url=server,
        cafile=pki / "ca.crt",
        cert=pki / "curioshelf-client.pem",
    )
    assert r["ok"]


@pytest.mark.parametrize("who", [None, "someone-else", "rogue"])
def test_everyone_else_is_refused(server, pki, tmp_path, who):
    with pytest.raises(PushError):
        push(
            STREAM,
            base_dir=tmp_path,
            url=server,
            cafile=pki / "ca.crt",
            cert=pki / f"{who}.pem" if who else None,
        )


def test_server_option_rules(tmp_path, pki):
    base = ["--project", str(tmp_path / "p")]
    with pytest.raises(SystemExit, match="allow-cn"):
        server_main(
            [
                *base,
                "--tls-client-ca",
                str(pki / "ca.crt"),
                "--tls-cert",
                str(pki / "server.crt"),
                "--tls-key",
                str(pki / "server.key"),
            ]
        )
    with pytest.raises(SystemExit, match="needs --tls-client-ca"):
        server_main([*base, "--auth", "mtls", "--host", "127.0.0.1"])
    with pytest.raises(SystemExit, match="needs TLS"):
        server_main(
            [*base, "--tls-client-ca", str(pki / "ca.crt"), "--tls-allow-cn", "x"]
        )
    assert isinstance(pki, Path)
