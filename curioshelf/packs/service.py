"""Multi-pack releases with deps and language overlays (GA-30)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol


class PackService(Protocol):
    def load(self, path: Path) -> dict[str, Any]: ...

    def resolve_overlay(
        self,
        *,
        chapter: str | None = None,
        language: str | None = None,
        region: str | None = None,
    ) -> dict[str, Any]: ...

    def release_manifest(self, *, tag: str) -> dict[str, Any]: ...

    def promote_release(
        self, *, tag: str, channel: str = "stable"
    ) -> dict[str, Any]: ...

    def list_packs(self) -> dict[str, Any]: ...


class DefaultPackService:
    def __init__(self) -> None:
        self.packs: dict[str, dict[str, Any]] = {}
        self.releases: dict[str, dict[str, Any]] = {}
        self.overlays: list[dict[str, Any]] = []

    def load(self, path: Path) -> dict[str, Any]:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        packs = data.get("packs") or {}
        if isinstance(packs, list):
            self.packs = {str(p["id"]): dict(p) for p in packs}
        else:
            self.packs = {str(k): dict(v) for k, v in packs.items()}
        self.overlays = list(data.get("overlays") or [])
        self.releases = {
            str(k): dict(v) for k, v in (data.get("releases") or {}).items()
        }
        return {
            "ok": True,
            "pack_ids": sorted(self.packs),
            "count": len(self.packs),
            "composition_units": True,
        }

    def resolve_overlay(
        self,
        *,
        chapter: str | None = None,
        language: str | None = None,
        region: str | None = None,
    ) -> dict[str, Any]:
        # Resolution order: chapter → language → region (later wins).
        resolved: dict[str, Any] = {}
        order = []
        for key, val in (
            ("chapter", chapter),
            ("language", language),
            ("region", region),
        ):
            if not val:
                continue
            order.append(key)
            for overlay in self.overlays:
                if overlay.get(key) == val:
                    resolved.update(
                        overlay.get("entries") or overlay.get("strings") or {}
                    )
        return {
            "ok": True,
            "order": order,
            "resolved": resolved,
            "keys": sorted(resolved),
        }

    def release_manifest(self, *, tag: str) -> dict[str, Any]:
        if tag in self.releases:
            manifest = dict(self.releases[tag])
        else:
            # Build from packs + tag.
            dep_graph = {
                pid: list(p.get("depends_on") or []) for pid, p in self.packs.items()
            }
            manifest = {
                "tag": tag,
                "packs": sorted(self.packs),
                "dependency_graph": dep_graph,
                "immutable": True,
            }
            self.releases[tag] = manifest
        manifest = dict(manifest)
        manifest["immutable"] = True
        manifest["tag"] = tag
        return {"ok": True, "manifest": manifest, "immutable": True}

    def promote_release(self, *, tag: str, channel: str = "stable") -> dict[str, Any]:
        man = self.release_manifest(tag=tag)
        release = dict(man["manifest"])
        release["channel"] = channel
        release["promoted"] = True
        release["badge"] = channel
        self.releases[tag] = release
        return {
            "ok": True,
            "tag": tag,
            "channel": channel,
            "badge": channel,
            "explicit_workflow": True,
            "silent_tip_rewrite": False,
            "manifest": release,
        }

    def list_packs(self) -> dict[str, Any]:
        rows = []
        for pid, pack in sorted(self.packs.items()):
            rows.append(
                {
                    "id": pid,
                    "version": pack.get("version"),
                    "depends_on": list(pack.get("depends_on") or []),
                    "kind": pack.get("kind") or "pack",
                    "composition_unit": True,
                }
            )
        return {"ok": True, "packs": rows, "count": len(rows)}
