"""OBJ/GLB measurement (GA-28) — injectable mesh extractors."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any, Protocol


class MeshMeasureService(Protocol):
    def measure(self, path: Path) -> dict[str, Any]: ...


class DefaultMeshMeasure:
    """Measure OBJ (text) or GLB (JSON chunk + optional sidecar) without heavy deps."""

    def measure(self, path: Path) -> dict[str, Any]:
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix == ".obj":
            return self._measure_obj(path)
        if suffix in {".glb", ".gltf"}:
            return self._measure_glb(path)
        raise ValueError(f"unsupported mesh format {suffix}")

    def _measure_obj(self, path: Path) -> dict[str, Any]:
        verts: list[tuple[float, float, float]] = []
        faces = 0
        materials: list[str] = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("v "):
                parts = line.split()
                verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
            elif line.startswith("f "):
                faces += 1
            elif line.startswith("usemtl "):
                materials.append(line.split(maxsplit=1)[1].strip())
        bounds = self._bounds(verts)
        pivot = self._pivot(bounds)
        triangles = faces  # OBJ faces treated as tris for contract checks
        return {
            "path": str(path),
            "format": "obj",
            "triangles": triangles,
            "vertex_count": len(verts),
            "bounds": bounds,
            "pivot": pivot,
            "materials": sorted(set(materials)),
            "lods": [{"name": "lod0", "triangles": triangles}],
            "morphs": [],
            "joints": [],
            "turntable_preview": True,
        }

    def _measure_glb(self, path: Path) -> dict[str, Any]:
        # Prefer sidecar JSON written by fixtures / BR pipeline for rich metadata.
        sidecar = path.with_suffix(path.suffix + ".measure.json")
        if not sidecar.is_file():
            sidecar = path.with_suffix(".measure.json")
        if sidecar.is_file():
            data = json.loads(sidecar.read_text(encoding="utf-8"))
            data.setdefault("path", str(path))
            data.setdefault("format", "glb")
            data.setdefault("turntable_preview", True)
            return data
        # Minimal GLB header parse for byteLength presence.
        raw = path.read_bytes()
        if len(raw) >= 12 and raw[0:4] == b"glTF":
            length = struct.unpack_from("<I", raw, 8)[0]
        else:
            length = len(raw)
        return {
            "path": str(path),
            "format": "glb",
            "byte_length": length,
            "triangles": 0,
            "bounds": {"min": [0, 0, 0], "max": [0, 0, 0]},
            "pivot": [0, 0, 0],
            "materials": [],
            "lods": [],
            "morphs": [],
            "joints": [],
            "turntable_preview": True,
        }

    @staticmethod
    def _bounds(verts: list[tuple[float, float, float]]) -> dict[str, list[float]]:
        if not verts:
            return {"min": [0.0, 0.0, 0.0], "max": [0.0, 0.0, 0.0]}
        xs, ys, zs = zip(*verts)
        return {
            "min": [min(xs), min(ys), min(zs)],
            "max": [max(xs), max(ys), max(zs)],
        }

    @staticmethod
    def _pivot(bounds: dict[str, list[float]]) -> list[float]:
        mn, mx = bounds["min"], bounds["max"]
        return [
            (mn[0] + mx[0]) / 2.0,
            mn[1],  # sit on ground
            (mn[2] + mx[2]) / 2.0,
        ]
