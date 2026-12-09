"""``python -m curioshelf.importfmt import|check|export`` (the ldapadd / ldapsearch of CurioShelf)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from curioshelf.importfmt.apply import import_stream
from curioshelf.importfmt.export import export_project


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="curioshelf.importfmt", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, helptext in (
        ("import", "apply a stream to a project"),
        ("check", "validate only; write nothing"),
    ):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("file", help="YAML stream, or - for stdin")
        p.add_argument(
            "--project",
            required=True,
            type=Path,
            help="CurioShelf project root (holds media/cas)",
        )
        p.add_argument(
            "--base",
            type=Path,
            help="folder that file: paths resolve against (default: the stream's folder)",
        )
        p.add_argument(
            "--verify",
            action="store_true",
            help="re-hash every digest-referenced blob (slow)",
        )
        p.add_argument(
            "--prune",
            action="store_true",
            help="delete entities/cells of the kinds in the stream that the stream does not name",
        )
        if name == "import":
            p.add_argument(
                "-c",
                "--continue-on-error",
                action="store_true",
                help="apply valid records even if others fail",
            )
    ex = sub.add_parser("export", help="write the project as a stream on stdout")
    ex.add_argument("--project", required=True, type=Path)
    lo = sub.add_parser("locales", help="the locale registry with each locale's completeness, as JSON")
    lo.add_argument("--project", required=True, type=Path)
    lo.add_argument("--work", metavar="LOCALE", help="list what LOCALE still needs (stale, fallback, missing)")
    el = sub.add_parser("export-locale", help="one locale as a {key#variant: text} JSON table on stdout")
    el.add_argument("locale")
    el.add_argument("--project", required=True, type=Path)
    el.add_argument("--effective", action="store_true", help="fill gaps from the fallback chain")
    el.add_argument("--fresh-only", action="store_true", help="leave out stale strings")
    pl = sub.add_parser("pull-locale", help="one locale of a running server as a {key#variant: text} JSON table on stdout")
    pl.add_argument("locale")
    pl.add_argument("--url", required=True)
    pl.add_argument("--project", help="project name on a multi-project server")
    pl.add_argument("--token-file", type=Path)
    pl.add_argument("--cafile", type=Path)
    pl.add_argument("--cert", type=Path, help="PEM with your client certificate then its private key (mutual TLS)")
    pl.add_argument("--effective", action="store_true", help="fill gaps from the fallback chain")
    pl.add_argument("--fresh-only", action="store_true", help="leave out stale strings")
    pu = sub.add_parser(
        "push", help="send a stream and its blobs to a running CurioShelf server"
    )
    pu.add_argument("file", help="YAML stream, or - for stdin")
    pu.add_argument("--url", required=True, help="e.g. https://curioshelf.example.org")
    pu.add_argument(
        "--token-file",
        type=Path,
        help="file holding the bearer token (never pass tokens on argv)",
    )
    pu.add_argument(
        "--base",
        type=Path,
        help="folder that file: paths resolve against (default: the stream's folder)",
    )
    pu.add_argument(
        "--cafile",
        type=Path,
        help="PEM certificate to trust for https (the server's own, if self-signed)",
    )
    pu.add_argument(
        "--project",
        help="project name on a multi-project server (the URL is then .../api/v1/projects/NAME)",
    )
    pu.add_argument(
        "--cert",
        type=Path,
        help="PEM with your client certificate then its private key, for servers that require one (mutual TLS)",
    )
    pu.add_argument(
        "--dry-run", action="store_true", help="validate on the server; upload nothing"
    )
    pu.add_argument(
        "--origin",
        help="what is making this change, recorded in the change set log (e.g. nightly-pipeline, submediant)",
    )
    pu.add_argument(
        "--kind",
        choices=["pipeline", "web-ui", "agent", "manual", "import"],
        help="what sort of origin it is (default: import)",
    )
    pu.add_argument(
        "--run-id", help="your own id for this run (a build number, a job id)"
    )
    pu.add_argument("--note", help="free text kept with the change set")
    pu.add_argument(
        "--prune",
        action="store_true",
        help="delete entities/cells of the kinds in the stream that the stream does not name",
    )
    pu.add_argument("-c", "--continue-on-error", action="store_true")
    pu.add_argument("--verify", action="store_true")
    ns = ap.parse_args(argv)

    if ns.cmd == "pull-locale":
        from curioshelf.importfmt.push import PushError, pull_locale

        token = (
            ns.token_file.read_text(encoding="utf-8").strip()
            if ns.token_file
            else os.environ.get("CURIOSHELF_TOKEN")
        )
        try:
            table = pull_locale(
                ns.locale, url=ns.url, token=token, cafile=ns.cafile, cert=ns.cert, project=ns.project,
                effective=ns.effective, fresh_only=ns.fresh_only,
            )
        except PushError as exc:
            print(f"pull failed: {exc}", file=sys.stderr)
            return 2
        json.dump(table, sys.stdout, indent=1, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0

    if ns.cmd == "push":
        from curioshelf.importfmt.push import PushError, push

        if ns.file == "-":
            text, base = sys.stdin.read(), ns.base or Path.cwd()
        else:
            text, base = (
                Path(ns.file).read_text(encoding="utf-8"),
                ns.base or Path(ns.file).resolve().parent,
            )
        token = (
            ns.token_file.read_text(encoding="utf-8").strip()
            if ns.token_file
            else os.environ.get("CURIOSHELF_TOKEN")
        )
        try:
            report = push(
                text,
                base_dir=base,
                url=ns.url,
                token=token,
                dry_run=ns.dry_run,
                continue_on_error=ns.continue_on_error,
                verify=ns.verify,
                cafile=ns.cafile,
                cert=ns.cert,
                project=ns.project,
                origin=ns.origin,
                kind=ns.kind,
                run_id=ns.run_id,
                note=ns.note,
                prune=ns.prune,
                log=lambda m: print(m, file=sys.stderr),
            )
        except PushError as exc:
            print(f"push failed: {exc}", file=sys.stderr)
            return 2
        json.dump(report, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0 if report.get("ok") else 1

    if ns.cmd in ("locales", "export-locale"):
        from curioshelf.l10n import catalogue as L
        from curioshelf.project_kinds import read_project_kinds

        kinds = read_project_kinds(ns.project)
        if ns.cmd == "locales":
            out: object = (
                L.completeness(kinds, L.normalise_locale(ns.work))
                if ns.work
                else {"source": L.source_locale(kinds), "locales": L.completeness_all(kinds)}
            )
        else:
            loc = L.normalise_locale(ns.locale)
            if loc not in kinds.locales:
                print(f"no locale {loc!r}", file=sys.stderr)
                return 1
            out = L.export_table(kinds, loc, effective=ns.effective, include_stale=not ns.fresh_only)
        json.dump(out, sys.stdout, indent=1, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0

    if ns.cmd == "export":
        sys.stdout.write(export_project(ns.project))
        return 0

    if ns.file == "-":
        text, base = sys.stdin.read(), ns.base or Path.cwd()
    else:
        text, base = (
            Path(ns.file).read_text(encoding="utf-8"),
            ns.base or Path(ns.file).resolve().parent,
        )
    report = import_stream(
        text,
        project_root=ns.project,
        base_dir=base,
        dry_run=ns.cmd == "check",
        continue_on_error=getattr(ns, "continue_on_error", False),
        verify=ns.verify,
        prune=ns.prune,
    )
    json.dump(report.as_dict(), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
