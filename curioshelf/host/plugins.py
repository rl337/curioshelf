"""Host tool discovery via project curioshelf.json (GA-09, GA-10)."""

from __future__ import annotations

import importlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from curioshelf.cms.spec import EXIT_OK, Arg, Result
from curioshelf.tools.registry import TOOLS, Tool, list_tools


class HostPluginRegistry(Protocol):
    def discover(self, project_root: Path) -> dict[str, Any]: ...

    def register_project_tools(self, project_root: Path) -> dict[str, Any]: ...

    def list_namespaces(self) -> list[str]: ...


@dataclass
class _Registered:
    name: str
    namespace: str
    source: str
    dry_run: bool = True
    backends: tuple[str, ...] = ("mock",)


@dataclass
class DefaultHostPluginRegistry:
    """Discover and register host tools from ``curioshelf.json`` plugins block.

    Host packages (FOLK, PBD, …) register via ``plugins.imports`` — CurioShelf
    never hard-imports them. Already-registered tool names are catalogued only.
    """

    registered: dict[str, _Registered] = field(default_factory=dict)
    _ephemeral: set[str] = field(default_factory=set)

    def list_namespaces(self) -> list[str]:
        return sorted({r.namespace for r in self.registered.values()})

    def discover(self, project_root: Path) -> dict[str, Any]:
        project_root = Path(project_root)
        cfg = _load_plugins_config(project_root)
        declared = list(cfg.get("tools") or [])
        imports = list(cfg.get("imports") or [])
        return {
            "ok": True,
            "project_root": str(project_root),
            "declared": declared,
            "imports": imports,
            "namespaces": sorted(
                {
                    *(
                        str(t.get("namespace") or _ns(t.get("name", "")))
                        for t in declared
                    ),
                    *(_ns(i) for i in imports if "." in i),
                }
            ),
        }

    def register_project_tools(self, project_root: Path) -> dict[str, Any]:
        project_root = Path(project_root)
        cfg = _load_plugins_config(project_root)
        added: list[str] = []
        import_errors: list[str] = []

        for mod_name in cfg.get("imports") or []:
            try:
                importlib.import_module(str(mod_name))
            except Exception as exc:
                import_errors.append(f"{mod_name}: {exc}")
                continue

        for spec in cfg.get("tools") or []:
            name = str(spec["name"])
            namespace = str(spec.get("namespace") or _ns(name))
            backends = tuple(spec.get("backends") or ("mock", "live"))
            dry_run = bool(spec.get("dry_run", True))
            help_text = str(spec.get("help") or f"Host tool {name}")
            if name in TOOLS and name not in self._ephemeral:
                self.registered[name] = _Registered(
                    name=name,
                    namespace=namespace,
                    source="project+module",
                    dry_run=dry_run,
                    backends=backends,
                )
                added.append(name)
                continue
            fn = _make_host_tool(name=name, backends=backends, dry_run=dry_run)
            TOOLS[name] = Tool(
                name=name,
                fn=fn,
                help=help_text,
                args=(
                    Arg("backend", default="mock"),
                    Arg("dry_run", default=False, switch=True),
                    Arg("message", default=""),
                    Arg("entity_id", default=""),
                ),
                group=namespace,
            )
            self._ephemeral.add(name)
            self.registered[name] = _Registered(
                name=name,
                namespace=namespace,
                source="project",
                dry_run=dry_run,
                backends=backends,
            )
            added.append(name)

        # Catalogue any tools that appeared via imports (e.g. folk.*).
        for name in sorted(TOOLS):
            if name in self.registered:
                continue
            ns = _ns(name)
            if ns in {"folk", "pbd", "boulderroll", "gen"} or name in added:
                self.registered[name] = _Registered(
                    name=name,
                    namespace=ns,
                    source="import",
                    dry_run=True,
                    backends=("mock", "live"),
                )
                added.append(name)

        return {
            "ok": True,
            "registered": sorted(set(added)),
            "namespaces": self.list_namespaces(),
            "import_errors": import_errors,
            "tools": list_tools(),
            "count": len(self.registered),
        }


def _ns(name: str) -> str:
    return name.split(".", 1)[0] if "." in name else "host"


def _load_plugins_config(project_root: Path) -> dict[str, Any]:
    cfg_path = Path(project_root) / "curioshelf.json"
    if not cfg_path.is_file():
        return {}
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    return dict(data.get("plugins") or data.get("host_tools") or {})


def _make_host_tool(*, name: str, backends: tuple[str, ...], dry_run: bool):
    def fn(
        backend: str = "mock",
        dry_run: bool = False,
        message: str = "",
        entity_id: str = "",
    ) -> Result:
        if dry_run:
            return Result(
                code=EXIT_OK,
                data={
                    "ok": True,
                    "dry_run": True,
                    "tool": name,
                    "backend": backend,
                    "message": message,
                    "entity_id": entity_id,
                },
                out=[f"dry_run {name}"],
            )
        return Result(
            code=EXIT_OK,
            data={
                "ok": True,
                "tool": name,
                "backend": backend,
                "message": message or "pong",
                "entity_id": entity_id,
                "artifact_ids": [entity_id] if entity_id else [],
            },
            out=[message or "pong"],
        )

    return fn
