"""Host tool discovery via project curioshelf.json (GA-09, GA-10)."""

from __future__ import annotations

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

    FOLK in-tree tools (``folk.*``) are exposed as the ``folk`` namespace without
    hard-coding a FOLK-only repo-root search as the only path.
    """

    registered: dict[str, _Registered] = field(default_factory=dict)
    _ephemeral: set[str] = field(default_factory=set)

    def list_namespaces(self) -> list[str]:
        return sorted({r.namespace for r in self.registered.values()})

    def discover(self, project_root: Path) -> dict[str, Any]:
        project_root = Path(project_root)
        cfg = _load_plugins_config(project_root)
        declared = list(cfg.get("tools") or [])
        folk = [
            {"name": n, "namespace": "folk", "source": "builtin"}
            for n in sorted(TOOLS)
            if n.startswith("folk.")
        ]
        return {
            "ok": True,
            "project_root": str(project_root),
            "declared": declared,
            "folk_builtin": folk,
            "namespaces": sorted(
                {
                    *(
                        str(t.get("namespace") or _ns(t.get("name", "")))
                        for t in declared
                    ),
                    *(["folk"] if folk else []),
                }
            ),
        }

    def register_project_tools(self, project_root: Path) -> dict[str, Any]:
        project_root = Path(project_root)
        cfg = _load_plugins_config(project_root)
        added: list[str] = []
        for spec in cfg.get("tools") or []:
            name = str(spec["name"])
            namespace = str(spec.get("namespace") or _ns(name))
            backends = tuple(spec.get("backends") or ("mock", "live"))
            dry_run = bool(spec.get("dry_run", True))
            help_text = str(spec.get("help") or f"Host tool {name}")
            if name in TOOLS and name not in self._ephemeral:
                # Already a real in-tree tool — just track as discovered.
                self.registered[name] = _Registered(
                    name=name,
                    namespace=namespace,
                    source="project+builtin",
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
                    # No fixed choices — workers advertise backends (GA-15).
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
        # Always surface folk.* as folk namespace plugins (GA-10).
        for name in sorted(TOOLS):
            if name.startswith("folk.") and name not in self.registered:
                self.registered[name] = _Registered(
                    name=name,
                    namespace="folk",
                    source="builtin",
                    dry_run=True,
                    backends=("mock", "live"),
                )
                added.append(name)
        return {
            "ok": True,
            "registered": sorted(set(added)),
            "namespaces": self.list_namespaces(),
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
        # Backends list is advisory for discovery; workers may pull any advertised
        # backend and resolve secrets locally (GA-15).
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
        # Mock/live host tools for stories: deterministic echo.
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
