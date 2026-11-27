"""Command line over a universe repository (git-like CMS).

    python3 tools/cms.py --universe cast-aside refs
    python3 tools/cms.py --universe cast-aside run cast-aside --lm live --limit 5
    python3 tools/cms.py --universe cast-aside diff scratch/run-a scratch/run-b
    python3 tools/cms.py --universe cast-aside promote main --from scratch/run-a --merge
    python3 tools/cms.py --universe cast-aside edit prod/x --set place:pier /name '"Old Pier"'
    python3 tools/cms.py --universe cast-aside render scratch/run-a --out /tmp/record.md --lockplan

The parser is generated from the operation declarations in ``curioshelf.cms.ops``; every
subcommand is an operation the test harness can call in-process. Global options
(``--universe``, ``--db``, ``--principal``, ``--json``) may also follow the subcommand.

Exit codes: 0 ok · 1 refused (authz / validation / VCS rule / unreachable service) ·
2 usage, or a run that committed as partial · 3 conflicts left open in a staging area.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable

import curioshelf.cms.ops  # noqa: F401  (registers the operations)
from curioshelf.cms.core import Context, execute
from curioshelf.cms.spec import EXIT_CONFLICT, OPS, Arg, Result

__all__ = ["EXIT_CONFLICT", "build_parser", "main", "render_result"]

_GLOBALS = (
    (("--universe", "-u"), {"help": "universe id (production/c23s/universes/<id>.sqlite)"}),
    (("--db",), {"help": "repository path override"}),
    (("--principal",), {"help": "who is acting (default rafe.eggleston)"}),
    (("--json",), {"action": "store_true", "help": "print the operation's data as JSON"}),
)


def _add_globals(p: argparse.ArgumentParser, *, top: bool) -> None:
    for flags, kw in _GLOBALS:
        kw = dict(kw)
        if not top:
            kw["default"] = argparse.SUPPRESS  # only overrides when given after the subcommand
        p.add_argument(*flags, **kw)


def _add_arg(p: argparse.ArgumentParser, a: Arg) -> None:
    kw: dict[str, Any] = {"help": a.help or None}
    if a.positional:
        p.add_argument(a.name, **kw)
        return
    kw["dest"] = a.name
    if a.switch:
        p.add_argument(a.cli_flag, action="store_true", **kw)
        return
    if a.choices:
        kw["choices"] = a.choices
    if a.metavar:
        kw["metavar"] = a.metavar
    if a.nargs > 1:
        kw["nargs"] = a.nargs
    if a.many:
        kw["action"] = "append"
        kw["default"] = None
    else:
        kw["type"] = a.type
        kw["default"] = None
    p.add_argument(a.cli_flag, **kw)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="cms", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    _add_globals(ap, top=True)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, spec in OPS.items():
        sp = sub.add_parser(name, help=spec.help, description=spec.help)
        for a in spec.args:
            _add_arg(sp, a)
        _add_globals(sp, top=False)
    return ap


def params_from(ns: argparse.Namespace) -> dict[str, Any]:
    """argparse namespace → keyword arguments of the operation (CLI-given values only)."""
    spec = OPS[ns.cmd]
    out: dict[str, Any] = {}
    for a in spec.args:
        v = getattr(ns, a.name, None)
        if a.switch:
            if v:
                out[a.name] = True
        elif v is not None:
            out[a.name] = (
                [tuple(x) if isinstance(x, list) else x for x in v]
                if a.many
                else (tuple(v) if isinstance(v, list) else v)
            )
    return out


def render_result(r: Result, *, as_json: bool, out=None, err=None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    if as_json:
        out.write(json.dumps(r.data, indent=2, ensure_ascii=False, default=str) + "\n")
    else:
        out.write(r.stdout)
    err.write(r.stderr)
    return r.code


def main(
    argv: list[str] | None = None,
    *,
    context: Callable[[argparse.Namespace], Context] | None = None,
    default_principal: str = "rafe.eggleston",
) -> int:
    ns = build_parser().parse_args(argv)
    if context is not None:
        ctx = context(ns)
    else:
        ctx = Context(
            principal=ns.principal or default_principal,
            universe=ns.universe,
            db=Path(ns.db) if ns.db else None,
            log=lambda line: print(line, file=sys.stderr),
        )
    return render_result(execute(ctx, ns.cmd, params_from(ns)), as_json=bool(ns.json))


if __name__ == "__main__":
    sys.exit(main())
