"""CLI entry: ``curioshelf-web`` / ``python -m curioshelf.web.server``.

curioshelf-web --project /srv/curioshelf/pbd --create --auth token --host 0.0.0.0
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
        choices=["none", "token"],
        default=None,
        help="token: require a bearer token (needs --project). Default: token with --project on a non-loopback host, else none",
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
    if auth == "token" and not args.project:
        raise SystemExit("--auth token needs --project")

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

    uvicorn.run(
        "curioshelf.web.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
