"""Context + execute(): the one path every CMS operation takes, CLI or harness."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from curioshelf.c23s import paths as c23s_paths
from curioshelf.c23s.api import C23s, open_c23s, open_universe
from curioshelf.c23s.authz import AuthzError, Principal
from curioshelf.c23s.vcs import ConflictError, RecordValidationError, VcsError
from curioshelf.c23s.vcs.repository import Repository
from curioshelf.cms.spec import (
    EXIT_CONFLICT,
    EXIT_ERROR,
    EXIT_USAGE,
    OPS,
    Result,
    UsageError,
)

# (params of the `run` op) -> (completer, model label recorded on the commit)
ModelFactory = Callable[[dict[str, Any]], tuple[Callable[..., str], str]]


@dataclass
class Context:
    """Who is acting, on which universe repository, with which models and roots.

    The CLI builds one from its global options; the harness builds one per persona over a
    shared repository. Nothing in an operation reads argv, the environment or the clock
    except through here.
    """

    principal: str = "rafe.eggleston"
    universe: str | None = None
    db: Path | None = None
    repo_root: Path | None = None
    universes_root: Path | None = None
    work_root: Path | None = None
    models: dict[str, ModelFactory] = field(default_factory=dict)
    log: Callable[[str], None] | None = None
    api_: C23s | None = None

    def __post_init__(self) -> None:
        if self.repo_root is None:
            self.repo_root = c23s_paths.ROOT or Path.cwd()
        # Fill missing CMS roots without clobbering test/host monkeypatches.
        if c23s_paths.C23S_ROOT is None or c23s_paths.CAS_ROOT is None:
            kw: dict[str, Path] = {"root": self.repo_root}
            if c23s_paths.C23S_ROOT is not None:
                kw["c23s_root"] = c23s_paths.C23S_ROOT
            if c23s_paths.CAS_ROOT is not None:
                kw["cas_root"] = c23s_paths.CAS_ROOT
            c23s_paths.configure(**kw)
        if not self.models:
            from curioshelf.cms.models import default_models

            self.models = default_models()

    @property
    def universes_dir(self) -> Path:
        return self.universes_root or self.repo_root / "universes"

    @property
    def tempest_dir(self) -> Path:
        return self.work_root or self.repo_root / "production" / "tempest"

    def api(self) -> C23s:
        if self.api_ is None:
            if self.db is not None:
                self.api_ = open_c23s(Path(self.db))
            elif self.universe:
                self.api_ = open_universe(self.universe)
            else:
                raise UsageError("give --universe <id> or --db <path>")
        return self.api_

    def repo(self) -> Repository:
        return self.api().repository()

    def who(self) -> Principal:
        return Principal(self.principal)


def execute(ctx: Context, name: str, params: dict[str, Any] | None = None) -> Result:
    """Run one operation. Expected refusals become exit codes; bugs still raise."""
    op_ = OPS.get(name)
    if op_ is None:
        return Result(code=EXIT_USAGE, err=[f"unknown operation {name!r}"])
    try:
        kw = op_.bind(dict(params or {}))
        if op_.uses_universe and ctx.universe is None and ctx.db is None:
            ctx.universe = kw["universe"]
        return op_.fn(ctx, **kw)
    except UsageError as exc:
        return Result(
            code=EXIT_USAGE, data={"error": str(exc), "kind": "usage"}, err=[f"usage: {exc}"]
        )
    except ConflictError as exc:
        r = Result(
            code=EXIT_CONFLICT,
            data={"error": str(exc), "kind": "conflict", "conflicts": exc.conflicts},
        )
        r.note(f"conflict: {exc}")
        for c in exc.conflicts:
            r.note(f"  {c}")
        return r
    except RecordValidationError as exc:
        return Result(
            code=EXIT_ERROR,
            data={"error": str(exc), "kind": "validation", "validation": exc.errors},
            err=[str(exc)],
        )
    except AuthzError as exc:
        return Result(
            code=EXIT_ERROR, data={"error": str(exc), "kind": "authz"}, err=[f"error: {exc}"]
        )
    except VcsError as exc:
        return Result(
            code=EXIT_ERROR, data={"error": str(exc), "kind": "vcs"}, err=[f"error: {exc}"]
        )
    except (ConnectionError, TimeoutError) as exc:
        # a model host or service that could not be reached: nothing was committed
        return Result(
            code=EXIT_ERROR,
            data={"error": str(exc), "kind": "transport"},
            err=[f"error: could not reach a service: {exc}"],
        )
    except FileNotFoundError as exc:
        return Result(
            code=EXIT_ERROR, data={"error": str(exc), "kind": "missing_file"}, err=[f"error: {exc}"]
        )
