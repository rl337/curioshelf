"""Tool registry: declared arguments once, Studio + REST + tests share ``execute``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from curioshelf.cms.spec import EXIT_ERROR, EXIT_OK, EXIT_USAGE, Arg, Result, UsageError


@dataclass(frozen=True)
class Tool:
    name: str
    fn: Callable[..., Result]
    help: str
    args: tuple[Arg, ...]
    group: str = "general"


TOOLS: dict[str, Tool] = {}


class ToolFailed(AssertionError):
    def __init__(self, name: str, result: Result) -> None:
        super().__init__(f"tool {name} exited {result.code}: {result.stderr.strip() or result.data}")
        self.result = result


def tool(name: str, help: str, *args: Arg, group: str = "general") -> Callable:
    def deco(fn: Callable[..., Result]) -> Callable[..., Result]:
        if name in TOOLS:
            raise ValueError(f"tool {name!r} registered twice")
        TOOLS[name] = Tool(name=name, fn=fn, help=help, args=tuple(args), group=group)
        return fn

    return deco


def list_tools(*, group: str | None = None) -> list[dict[str, Any]]:
    rows = []
    for name, t in sorted(TOOLS.items()):
        if group and t.group != group:
            continue
        rows.append(
            {
                "name": name,
                "help": t.help,
                "group": t.group,
                "args": [
                    {
                        "name": a.name,
                        "type": a.type.__name__,
                        "positional": a.positional,
                        "switch": a.switch,
                        "help": a.help,
                        "default": a.default,
                        "choices": list(a.choices) if a.choices else None,
                    }
                    for a in t.args
                ],
            }
        )
    return rows


def execute(name: str, params: dict[str, Any] | None = None) -> Result:
    """Run a registered tool; returns Result (never raises for tool business failures)."""
    t = TOOLS.get(name)
    if t is None:
        return Result(code=EXIT_USAGE, data={"kind": "usage"}, err=[f"unknown tool {name!r}"])
    try:
        bound = _bind(t, params or {})
        return t.fn(**bound)
    except UsageError as exc:
        return Result(code=EXIT_USAGE, data={"kind": "usage"}, err=[str(exc)])
    except Exception as exc:  # noqa: BLE001 — surface as tool failure
        return Result(code=EXIT_ERROR, data={"kind": "error"}, err=[str(exc)])


def _bind(t: Tool, params: dict[str, Any]) -> dict[str, Any]:
    known = {a.name: a for a in t.args}
    unknown = sorted(set(params) - set(known))
    if unknown:
        raise UsageError(f"{t.name}: unknown argument(s) {unknown}; takes {sorted(known)}")
    out: dict[str, Any] = {}
    for a in t.args:
        if a.name not in params or params[a.name] is None:
            if a.positional and a.default is None and not a.switch:
                raise UsageError(f"{t.name}: missing required argument {a.name!r}")
            out[a.name] = False if a.switch else ([] if a.many else a.default)
            continue
        v = params[a.name]
        if a.switch:
            out[a.name] = bool(v)
        elif a.type is bool and not a.switch:
            out[a.name] = bool(v)
        elif a.type is int and not isinstance(v, bool):
            out[a.name] = int(v)
        elif a.type is float and not isinstance(v, bool):
            out[a.name] = float(v)
        else:
            out[a.name] = v
        if a.choices and out[a.name] not in a.choices:
            raise UsageError(f"{t.name}: {a.name} must be one of {a.choices}")
    return out


def ok(name: str, **params: Any) -> Any:
    """Harness helper: execute and require exit 0."""
    res = execute(name, params)
    if res.code != EXIT_OK:
        raise ToolFailed(name, res)
    return res.data
