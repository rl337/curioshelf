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
    p.add_argument(
        "--project",
        type=Path,
        help="project folder (with --projects-root: the project's name; omit for a hub-wide admin token)",
    )
    p.add_argument(
        "--projects-root",
        type=Path,
        help="a multi-project server's folder: without --project the token is an admin token valid for every project",
    )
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
    if args.projects_root:
        from curioshelf.web.hub import hub_root, valid_name

        if args.project is None:
            root = hub_root(args.projects_root)
            (root / "config").mkdir(parents=True, exist_ok=True)
        else:
            if not valid_name(str(args.project)):
                raise SystemExit(f"bad project name {str(args.project)!r}")
            root = args.projects_root / args.project
            if not (root / "curioshelf.json").is_file():
                raise SystemExit(f"no project {args.project} in {args.projects_root}")
    elif args.project is None:
        raise SystemExit("--project (or --projects-root) is required")
    else:
        root = args.project
        if args.create and not (root / "curioshelf.json").is_file():
            from curioshelf.web.app import _open_fixed_project

            _open_fixed_project(root.resolve(), True)
        if not (root / "curioshelf.json").is_file():
            raise SystemExit(f"{root} is not a CurioShelf project")
    res = DefaultTokenService().issue(
        project_root=root,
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


def migrate_layout(argv: list[str]) -> None:
    """Turn a one-project data layout into the multi-project one (see hub.migrate_single_project)."""
    from curioshelf.web.hub import migrate_single_project

    p = argparse.ArgumentParser(prog="curioshelf-web migrate-layout")
    p.add_argument(
        "--db",
        required=True,
        type=Path,
        help="folder holding the single project (becomes the projects root)",
    )
    p.add_argument(
        "--files", type=Path, help="folder holding its blobs (becomes the files root)"
    )
    p.add_argument("--name", required=True, help="name the project gets")
    args = p.parse_args(argv)
    if migrate_single_project(args.db, args.files, args.name):
        print(
            f"migrated {args.db} into {args.db / args.name}"
            + (f" and {args.files} into {args.files / args.name}" if args.files else "")
        )
    else:
        print("nothing to migrate")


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
        home = args.project or (
            args.projects_root / ".hub" if args.projects_root else None
        )
        if not home:
            raise SystemExit(
                "--tls-self-signed needs --project or --projects-root (the certificate is kept inside it)"
            )
        from curioshelf.web.tls import ensure_self_signed

        names = [n for item in (args.tls_name or []) for n in item.split(",") if n]
        out = ensure_self_signed(home / "config" / "tls", names or None)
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
    if argv and argv[0] == "migrate-layout":
        return migrate_layout(argv[1:])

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
        "--projects-root",
        type=Path,
        help="serve many projects, one per subfolder, at /api/v1/projects/<name>/... (each in its own worker process)",
    )
    parser.add_argument(
        "--files-root",
        type=Path,
        help="with --projects-root: keep each project's blob store in <files-root>/<name> (e.g. on a big volume)",
    )
    parser.add_argument(
        "--idle-minutes",
        type=float,
        default=None,
        help="with --projects-root: stop a project's worker after this long without requests (default 30)",
    )
    parser.add_argument(
        "--uds",
        type=Path,
        help="listen on a unix socket instead of a port (used by the hub for its workers)",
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
        "token"
        if (args.project or args.projects_root) and not _loopback(args.host)
        else "none"
    )
    if auth == "none" and not _loopback(args.host):
        raise SystemExit(
            f"refusing to listen on {args.host} without authentication; use --auth token (with --project) "
            "or bind 127.0.0.1 behind an authenticating proxy"
        )
    if args.project and args.projects_root:
        raise SystemExit("use either --project or --projects-root")
    if auth in ("token", "mtls") and not (args.project or args.projects_root):
        raise SystemExit(f"--auth {auth} needs --project or --projects-root")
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
    if args.projects_root:
        os.environ["CURIOSHELF_PROJECTS_ROOT"] = str(args.projects_root)
        if args.files_root:
            os.environ["CURIOSHELF_FILES_ROOT"] = str(args.files_root)
        if args.idle_minutes is not None:
            os.environ["CURIOSHELF_IDLE_MINUTES"] = str(args.idle_minutes)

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

    where: dict = (
        {"uds": str(args.uds)} if args.uds else {"host": args.host, "port": args.port}
    )
    uvicorn.run(
        "curioshelf.web.app:create_app",
        factory=True,
        **where,
        reload=args.reload,
        ssl_certfile=str(tls.cert) if tls else None,
        ssl_keyfile=str(tls.key) if tls else None,
        **tls_kwargs,
    )


if __name__ == "__main__":
    main()
