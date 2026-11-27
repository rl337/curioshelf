"""Operation registry: each CMS operation declares its arguments once.

The command line builds its parser from these declarations and the test harness binds
keyword arguments against the same declarations, so the two cannot drift apart: an
argument exists for both or for neither (``tests/unit/scenarios`` checks parity).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

EXIT_OK = 0
EXIT_ERROR = 1  # refused: authz, validation, VCS rule
EXIT_USAGE = 2  # bad arguments
EXIT_CONFLICT = 3  # staging left open with conflicts
EXIT_PARTIAL = 2  # a run committed with failures (same code the run script always used)


class UsageError(ValueError):
    """Arguments that do not fit the operation (CLI: exit 2)."""


@dataclass(frozen=True)
class Arg:
    """One argument of an operation.

    ``name`` is the Python keyword (harness) and the argparse ``dest`` (CLI). Positional
    arguments are required. ``flag`` overrides the CLI spelling (default ``--name-with-dashes``).
    ``nargs`` > 1 makes each value a tuple; ``many`` lets the option repeat (list).
    """

    name: str
    type: type = str
    positional: bool = False
    default: Any = None
    help: str = ""
    flag: str | None = None
    choices: tuple[str, ...] | None = None
    switch: bool = False  # boolean --flag
    many: bool = False
    nargs: int = 1
    metavar: tuple[str, ...] | str | None = None

    @property
    def cli_flag(self) -> str:
        return self.flag or "--" + self.name.replace("_", "-")


@dataclass
class Result:
    """What every operation returns. ``data`` is for programs (and the harness);
    ``out`` / ``err`` are the lines the command line prints."""

    code: int = EXIT_OK
    data: Any = None
    out: list[str] = field(default_factory=list)
    err: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.code == EXIT_OK

    def say(self, line: str = "") -> Result:
        self.out.append(line)
        return self

    def note(self, line: str) -> Result:
        self.err.append(line)
        return self

    @property
    def stdout(self) -> str:
        return "".join(line + "\n" for line in self.out)

    @property
    def stderr(self) -> str:
        return "".join(line + "\n" for line in self.err)


@dataclass(frozen=True)
class Op:
    name: str
    fn: Callable[..., Result]
    help: str
    args: tuple[Arg, ...]
    writes: bool  # changes the repository (documentation; authz is the store's job)
    uses_universe: bool  # has a `universe` argument that can select the repository

    def bind(self, params: dict[str, Any]) -> dict[str, Any]:
        """Validate keyword arguments against the declaration; fill defaults."""
        known = {a.name: a for a in self.args}
        unknown = sorted(set(params) - set(known))
        if unknown:
            raise UsageError(f"{self.name}: unknown argument(s) {unknown}; takes {sorted(known)}")
        out: dict[str, Any] = {}
        for a in self.args:
            if a.name not in params or params[a.name] is None:
                if a.positional:
                    raise UsageError(f"{self.name}: missing required argument {a.name!r}")
                out[a.name] = False if a.switch else ([] if a.many else a.default)
                continue
            v = params[a.name]
            out[a.name] = _coerce(self.name, a, v)
        return out


def _coerce(op: str, a: Arg, v: Any) -> Any:
    if a.switch:
        if not isinstance(v, bool):
            raise UsageError(f"{op}: {a.name} is a switch (True/False)")
        return v
    if a.many:
        if not isinstance(v, (list, tuple)):
            raise UsageError(f"{op}: {a.name} takes a list")
        return [_one(op, a, x) for x in v]
    return _one(op, a, v)


def _one(op: str, a: Arg, v: Any) -> Any:
    if a.nargs > 1:
        if not isinstance(v, (list, tuple)) or len(v) != a.nargs:
            raise UsageError(f"{op}: {a.name} takes {a.nargs} values")
        return tuple(str(x) for x in v)
    if isinstance(v, Path):
        v = str(v)
    if a.type is float and isinstance(v, int) and not isinstance(v, bool):
        v = float(v)
    if not isinstance(v, a.type) or (isinstance(v, bool) and a.type is not bool):
        raise UsageError(f"{op}: {a.name} must be {a.type.__name__}, got {type(v).__name__}")
    if a.choices and v not in a.choices:
        raise UsageError(f"{op}: {a.name} must be one of {a.choices}")
    return v


OPS: dict[str, Op] = {}


def op(name: str, help: str, *args: Arg, writes: bool = False) -> Callable:
    def deco(fn: Callable[..., Result]) -> Callable[..., Result]:
        if name in OPS:
            raise ValueError(f"operation {name!r} registered twice")
        OPS[name] = Op(
            name=name,
            fn=fn,
            help=help,
            args=tuple(args),
            writes=writes,
            uses_universe=any(a.name == "universe" for a in args),
        )
        return fn

    return deco


def parse_json_value(text: str) -> Any:
    """CLI values: JSON text, or ``@path`` to read JSON from a file."""
    if text.startswith("@"):
        text = Path(text[1:]).read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise UsageError(f"not JSON: {text[:60]!r} ({exc.msg})") from exc
