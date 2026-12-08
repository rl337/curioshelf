"""CLI entry: ``curioshelf-web`` / ``python -m curioshelf.web.server``.

curioshelf-web --project /srv/curioshelf/pbd --create --auth token --host 0.0.0.0 --tls-self-signed
curioshelf-web issue-token --project /srv/curioshelf/pbd --principal agent --out agent.token
"""

from __future__ import annotations

import argparse
import ipaddress
import os
import stat
import sys
from pathlib import Path


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def issue_token(argv: list[str]) -> None:
    """Issue a token for a project, straight into a file (or stdout), never through argv."""
    from curioshelf.host.tokens import DefaultTokenService

    p = argparse.ArgumentParser(prog="curioshelf-web issue-token")
    p.add_argument("--project", required=True, type=Path)
    p.add_argument("--principal", default="agent", choices=["agent", "ci"])
    p.add_argument(
        "--scopes",
        default="project,jobs,tools,export",
        help="comma list; 'project' allows writes (import, blobs), 'tools' tool execution",
    )
    p.add_argument(
        "--create",
        action="store_true",
        help="create the project first if it does not exist",
    )
    p.add_argument(
        "--out",
        type=Path,
        help="write the token here (mode 600); default: print once on stdout",
    )
    args = p.parse_args(argv)
    if args.create and not (args.project / "curioshelf.json").is_file():
        from curioshelf.web.app import _open_fixed_project

        _open_fixed_project(args.project.resolve(), True)
    if not (args.project / "curioshelf.json").is_file():
        raise SystemExit(f"{args.project} is not a CurioShelf project")
    res = DefaultTokenService().issue(
        project_root=args.project,
        principal=args.principal,
        scopes=[s for s in args.scopes.split(",") if s],
    )
    if not res.get("ok"):
        raise SystemExit(res.get("error", "could not issue token"))
    token = str(res["token"])
    if args.out:
        fd = os.open(
            args.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR
        )
        with os.fdopen(fd, "w") as fh:
            fh.write(token + "\n")
        print(f"token for {args.principal} written to {args.out}", file=sys.stderr)
    else:
        print(token)


def _tls(args: argparse.Namespace):
    """Resolve the TLS options to certificate files (or None for plain http)."""
    if bool(args.tls_cert) != bool(args.tls_key):
        raise SystemExit("--tls-cert and --tls-key go together")
    if args.tls_cert and args.tls_self_signed:
        raise SystemExit("use either --tls-cert/--tls-key or --tls-self-signed")
    if args.tls_cert:
        for f in (args.tls_cert, args.tls_key):
            if not f.is_file():
                raise SystemExit(f"TLS file not found: {f}")
        from curioshelf.web.tls import TlsFiles, fingerprint

        return TlsFiles(
            args.tls_cert, args.tls_key, fingerprint(args.tls_cert.read_bytes())
        )
    if args.tls_self_signed:
        if not args.project:
            raise SystemExit(
                "--tls-self-signed needs --project (the certificate is kept inside it)"
            )
        from curioshelf.web.tls import ensure_self_signed

        names = [n for item in (args.tls_name or []) for n in item.split(",") if n]
        out = ensure_self_signed(args.project / "config" / "tls", names or None)
        verb = "generated" if out.generated else "using"
        print(
            f"TLS: {verb} self-signed certificate {out.cert}\n"
            f"TLS: sha256 fingerprint {out.fingerprint}\n"
            f"TLS: give clients that file (push --cafile, curl --cacert) so they can verify this server",
            file=sys.stderr,
        )
        return out
    return None


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "issue-token":
        return issue_token(argv[1:])

    parser = argparse.ArgumentParser(description="CurioShelf web UI (REST + JS)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--reload", action="store_true")
    parser.add_argument(
        "--project",
        type=Path,
        help="serve exactly this project; path-taking routes are disabled",
    )
    parser.add_argument(
        "--create", action="store_true", help="create --project if it does not exist"
    )
    parser.add_argument(
        "--auth",
        choices=["none", "token", "mtls"],
        default=None,
        help="token: require a bearer token; mtls: the client certificate is the credential (needs --tls-client-ca, --tls-allow-cn). Both need --project. Default: token with --project on a non-loopback host, else none",
    )
    parser.add_argument(
        "--tls-cert", type=Path, help="PEM certificate (chain) to serve https with"
    )
    parser.add_argument("--tls-key", type=Path, help="PEM private key for --tls-cert")
    parser.add_argument(
        "--tls-client-ca",
        type=Path,
        help="PEM CA bundle: require a client certificate signed by it (mutual TLS)",
    )
    parser.add_argument(
        "--tls-allow-cn",
        action="append",
        default=None,
        help="client certificate common name allowed to connect (repeatable or comma separated; required with --tls-client-ca)",
    )
    parser.add_argument(
        "--tls-self-signed",
        action="store_true",
        help="serve https with a self-signed certificate kept in <project>/config/tls (created on first use)",
    )
    parser.add_argument(
        "--tls-name",
        action="append",
        default=None,
        help="host name or IP the self-signed certificate must cover (repeatable; default: localhost, 127.0.0.1, ::1, this host's name)",
    )
    parser.add_argument(
        "--insecure-http",
        action="store_true",
        help="allow plain http with tokens on a non-loopback address (only behind a proxy that terminates TLS)",
    )
    args = parser.parse_args(argv)

    auth = args.auth or (
        "token" if args.project and not _loopback(args.host) else "none"
    )
    if auth == "none" and not _loopback(args.host):
        raise SystemExit(
            f"refusing to listen on {args.host} without authentication; use --auth token (with --project) "
            "or bind 127.0.0.1 behind an authenticating proxy"
        )
    if auth in ("token", "mtls") and not args.project:
        raise SystemExit(f"--auth {auth} needs --project")
    cns = [
        c for item in (args.tls_allow_cn or []) for c in item.split(",") if c.strip()
    ]
    if auth == "mtls" and not (args.tls_client_ca and cns):
        raise SystemExit(
            "--auth mtls needs --tls-client-ca and at least one --tls-allow-cn"
        )
    if args.tls_client_ca and not cns:
        raise SystemExit(
            "--tls-client-ca needs --tls-allow-cn: say which certificate names may connect"
        )
    if args.tls_client_ca and not args.tls_client_ca.is_file():
        raise SystemExit(f"TLS file not found: {args.tls_client_ca}")

    tls = _tls(args)
    if args.tls_client_ca and tls is None:
        raise SystemExit(
            "--tls-client-ca needs TLS: add --tls-cert/--tls-key or --tls-self-signed"
        )
    if (
        auth == "token"
        and tls is None
        and not _loopback(args.host)
        and not args.insecure_http
    ):
        raise SystemExit(
            "bearer tokens would cross the network in clear text. Serve https (--tls-self-signed, or "
            "--tls-cert/--tls-key), or pass --insecure-http if a proxy in front terminates TLS"
        )

    try:
        import uvicorn
    except ImportError as exc:
        raise SystemExit(
            "uvicorn/fastapi required: pip install 'curioshelf[web]' "
            "or pip install fastapi uvicorn"
        ) from exc

    # the factory is built by uvicorn (also under --reload), so pass settings through the environment
    os.environ["CURIOSHELF_AUTH"] = auth
    if args.project:
        os.environ["CURIOSHELF_PROJECT"] = str(args.project)
        os.environ["CURIOSHELF_CREATE"] = "1" if args.create else "0"

    tls_kwargs: dict = {}
    if args.tls_client_ca:
        import ssl

        from curioshelf.web.mtls import ALLOW_ENV, ClientCertProtocol

        os.environ[ALLOW_ENV] = ",".join(cns)
        tls_kwargs = {
            "ssl_ca_certs": str(args.tls_client_ca),
            "ssl_cert_reqs": ssl.CERT_REQUIRED,
            "http": ClientCertProtocol,
        }
        print(
            f"TLS: client certificate required (CA {args.tls_client_ca}); allowed CN: {', '.join(cns)}",
            file=sys.stderr,
        )

    uvicorn.run(
        "curioshelf.web.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
        ssl_certfile=str(tls.cert) if tls else None,
        ssl_keyfile=str(tls.key) if tls else None,
        **tls_kwargs,
    )


if __name__ == "__main__":
    main()
