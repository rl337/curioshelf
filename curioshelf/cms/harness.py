"""In-process CMS harness: the command line's operations without the command line.

    h = CmsHarness(db=tmp / "u.sqlite", repo_root=tmp, models={"nemotron": scripted(...)})
    h.as_("mina").ok("ingest", universe="wonder", ref="ingest/wonder")
    run = h.as_("frances").ok("run", universe="wonder", lm="nemotron", run_id="nemo")
    res = h.as_("quinn").run("promote", target="main", source=run["head"], merge=True)
    assert res.code == 1 and res.data["kind"] == "authz"

Every call goes through ``curioshelf.cms.core.execute`` with the same argument
declarations the CLI parses, so a story that passes here passes at the prompt.
``cli()`` additionally runs the real argv parser for the few tests that are about spelling.
"""

from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

import curioshelf.cms.ops  # noqa: F401  (registers the operations)
from curioshelf.cms.core import Context, execute
from curioshelf.cms.models import default_models, scripted
from curioshelf.cms.spec import Result

PERSONAS = {
    "rafe": "rafe.eggleston",
    "carter": "carter.goodridge",
    "harlan": "harlan.jessop",
    "dace": "dace.tsutsuma",
    "frances": "frances.walden",
    "karin": "karin.bergeron",
    "scot": "scot.allin",
    "peter": "peter.docteur",
    "stephen": "stephen.mayhew",
    "jules": "jules.mayhew",
    "mina": "mina.ashton",
    "quinn": "quinn.avery",
}


class OperationFailed(AssertionError):
    def __init__(self, op: str, result: Result) -> None:
        super().__init__(f"{op} exited {result.code}: {result.stderr.strip() or result.data}")
        self.result = result


class CmsHarness:
    def __init__(
        self,
        *,
        db: Path,
        repo_root: Path,
        principal: str = "rafe.eggleston",
        models: dict[str, Callable[..., str]] | None = None,
        universes_root: Path | None = None,
        work_root: Path | None = None,
        _ctx: Context | None = None,
    ) -> None:
        if _ctx is not None:
            self.ctx = _ctx
            return
        registry = default_models()
        for name, fn in (models or {}).items():
            registry[name] = scripted(fn, name)
        self.ctx = Context(
            principal=PERSONAS.get(principal, principal),
            db=Path(db),
            repo_root=Path(repo_root),
            universes_root=universes_root,
            work_root=work_root or Path(repo_root) / "work",
            models=registry,
        )
        self.log: list[str] = []

    # --- who ---

    def as_(self, persona: str) -> CmsHarness:
        """Same repository and models, acting as another persona (first name or id)."""
        h = CmsHarness(
            db=self.ctx.db,
            repo_root=self.ctx.repo_root,
            _ctx=replace(self.ctx, principal=PERSONAS.get(persona, persona)),
        )
        h.log = self.log
        return h

    def register_model(self, name: str, fn: Callable[..., str]) -> CmsHarness:
        """Make a completer available to ``run(lm=name)`` for every persona of this harness."""
        self.ctx.models[name] = scripted(fn, name)
        return self

    @property
    def principal(self) -> str:
        return self.ctx.principal

    # --- doing ---

    def run(self, op: str, **params: Any) -> Result:
        """Execute an operation; returns its Result whatever the exit code."""
        res = execute(self.ctx, op, params)
        self.log.append(f"[{self.ctx.principal}] {op} → {res.code}")
        return res

    def ok(self, op: str, **params: Any) -> Any:
        """Execute and require exit 0; returns the operation's data."""
        res = self.run(op, **params)
        if res.code != 0:
            raise OperationFailed(op, res)
        return res.data

    def refused(self, op: str, kind: str | None = None, **params: Any) -> Result:
        """Execute and require a refusal (non-zero); optionally of a given kind."""
        res = self.run(op, **params)
        if res.code == 0:
            raise AssertionError(f"{op} by {self.ctx.principal} was expected to be refused")
        if kind and (res.data or {}).get("kind") != kind:
            raise AssertionError(
                f"{op} refused as {(res.data or {}).get('kind')!r}, expected {kind!r}: {res.stderr}"
            )
        return res

    def cli(self, *argv: str) -> tuple[int, str, str]:
        """Run the real CLI parser over this harness's context (spelling tests)."""
        from curioshelf.cms.cli import main

        out, err = io.StringIO(), io.StringIO()
        import contextlib

        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(
                list(argv),
                context=lambda ns: replace(
                    self.ctx,
                    principal=PERSONAS.get(ns.principal, ns.principal)
                    if ns.principal
                    else self.ctx.principal,
                ),
            )
        return code, out.getvalue(), err.getvalue()

    # --- reading conveniences (all still operations) ---

    def get(self, rev: str, record_id: str, aspect: str | None = None) -> Any:
        res = self.run("show", rev=rev, record_id=record_id, aspect=aspect)
        return res.data if res.code == 0 else None

    def records(self, rev: str, type: str | None = None) -> dict[str, Any]:
        return self.ok("ls", rev=rev, type=type)

    def head(self, ref: str) -> str:
        return self.ok("commit", rev=ref)["commit_id"]

    def refs(self, **kw: Any) -> dict[str, dict[str, Any]]:
        return {r["name"]: r for r in self.ok("refs", **kw)}
