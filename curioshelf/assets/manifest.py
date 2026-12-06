"""PBD/BR manifest import + deterministic export / --check (GA-04…08)."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Protocol

from curioshelf.assets.cas import ContentAddressedStore, FilesystemCas
from curioshelf.assets.measure import ImageMeasureService, PillowImageMeasure
from curioshelf.project_kinds import ProjectKinds


class ManifestRoundTripService(Protocol):
    def import_pbd(
        self,
        *,
        game_root: Path,
        project_root: Path,
        kinds: ProjectKinds,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def import_br(
        self,
        *,
        game_root: Path,
        project_root: Path,
        kinds: ProjectKinds,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def export_pbd(
        self,
        *,
        project_root: Path,
        kinds: ProjectKinds,
        dest_root: Path,
        cas: ContentAddressedStore,
    ) -> dict[str, Any]: ...

    def export_check(
        self,
        *,
        project_root: Path,
        kinds: ProjectKinds,
        game_root: Path,
        cas: ContentAddressedStore,
    ) -> dict[str, Any]: ...


class DefaultManifestRoundTrip:
    def __init__(
        self,
        measure: ImageMeasureService | None = None,
        cas_factory: FilesystemCas | None = None,
    ) -> None:
        self.measure = measure or PillowImageMeasure()
        self.cas_factory = cas_factory or FilesystemCas()

    def import_pbd(
        self,
        *,
        game_root: Path,
        project_root: Path,
        kinds: ProjectKinds,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        game_root = Path(game_root)
        project_root = Path(project_root)
        man_path = game_root / "Assets" / "manifest.json"
        if not man_path.is_file():
            raise FileNotFoundError(f"missing {man_path}")
        data = json.loads(man_path.read_text(encoding="utf-8"))
        assets = data.get("assets") or []
        cas = self.cas_factory.bind(project_root)
        imported: list[str] = []
        changed = 0
        for row in assets:
            aid = str(row["id"])
            category = str(row.get("category") or "match3-piece")
            if category not in kinds.templates:
                # Auto-register minimal kind so import does not fork CurioShelf
                kinds.register_templates(
                    {
                        category: {
                            "id": category,
                            "label": category,
                            "required_states": [{"name": "still"}],
                        }
                    }
                )
            rel = row.get("file")
            if not rel:
                raise ValueError(f"asset {aid} missing file path provenance")
            src = game_root / rel
            if not src.is_file():
                raise FileNotFoundError(str(src))
            raw = src.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            claimed = row.get("sha256")
            if not claimed:
                raise ValueError(f"asset {aid} missing sha256 provenance")
            if claimed != digest:
                raise ValueError(f"asset {aid} sha256 mismatch")
            existed = cas.has(digest)
            cas.put(
                raw,
                meta={
                    "path": rel,
                    "entity_id": aid,
                    "kind": category,
                    "provenance": dict(provenance or {}),
                    "handmade": bool((row.get("vector") or {}).get("handmade")),
                    "intermediate": row.get("status") == "intermediate",
                    "generator": row.get("generator"),
                },
            )
            if not existed:
                changed += 1
            measurement = None
            if src.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                strip = row.get("strip") or {}
                frames = strip.get("frames")
                measurement = self.measure.measure(src, frames=frames)
            if aid not in kinds.entities:
                kinds.create_entity(
                    kind=category,
                    entity_id=aid,
                    name=aid,
                    status=str(row.get("status") or "placeholder"),
                    metadata={
                        "tier": row.get("tier"),
                        "size": row.get("pixel_size"),
                        "source_path": rel,
                    },
                )
            ent = kinds.entities[aid]
            ent.states["still"] = {
                "sha256": digest,
                "path": rel,
                "measurement": measurement,
            }
            strip = row.get("strip")
            if strip and strip.get("file"):
                sp = game_root / strip["file"]
                sraw = sp.read_bytes()
                sdig = cas.put(
                    sraw,
                    meta={"path": strip["file"], "entity_id": aid, "state": "strip"},
                )
                sm = self.measure.measure(sp, frames=strip.get("frames"))
                ent.states["strip"] = {
                    "sha256": sdig,
                    "path": strip["file"],
                    "frames": strip.get("frames"),
                    "fps": strip.get("fps"),
                    "measurement": sm,
                }
            vector = row.get("vector")
            if vector and vector.get("path"):
                vp = game_root / vector["path"]
                if vp.is_file():
                    vdig = cas.put(
                        vp.read_bytes(),
                        meta={
                            "path": vector["path"],
                            "handmade": bool(vector.get("handmade")),
                            "entity_id": aid,
                            "state": "vector",
                        },
                    )
                    ent.states["vector"] = {
                        "sha256": vdig,
                        "path": vector["path"],
                        "handmade": bool(vector.get("handmade")),
                    }
            imported.append(aid)
        return {
            "ok": True,
            "format": "pbd",
            "imported": imported,
            "count": len(imported),
            "bytes_changed": changed,
            "commit": changed > 0,
        }

    def import_br(
        self,
        *,
        game_root: Path,
        project_root: Path,
        kinds: ProjectKinds,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        game_root = Path(game_root)
        project_root = Path(project_root)
        cas = self.cas_factory.bind(project_root)
        paths = sorted((game_root / "authoring" / "assets").glob("*.manifest.json"))
        if not paths:
            raise FileNotFoundError("no authoring/assets/*.manifest.json")
        if "br-prop" not in kinds.templates:
            kinds.register_templates(
                {
                    "br-prop": {
                        "id": "br-prop",
                        "label": "Boulder Roll props",
                        "required_states": [{"name": "lod0"}, {"name": "lod1"}],
                        "metadata_keys": ["inventory_id"],
                    }
                }
            )
        imported: list[str] = []
        changed = 0
        for man_path in paths:
            row = json.loads(man_path.read_text(encoding="utf-8"))
            aid = str(row["id"])
            if aid not in kinds.entities:
                kinds.create_entity(
                    kind="br-prop",
                    entity_id=aid,
                    name=aid,
                    metadata={
                        "inventory_id": aid,
                        "contract": row.get("contract"),
                        "recipe": row.get("recipe"),
                        "seed": row.get("seed"),
                        "generator_sha256": row.get("generator_sha256"),
                        "provenance": dict(provenance or {}),
                    },
                )
            ent = kinds.entities[aid]
            exports = row.get("exports") or {}
            for lod, spec in exports.items():
                rel = spec["path"]
                claimed = spec.get("sha256")
                if not claimed:
                    raise ValueError(f"{aid} {lod} missing export sha256")
                src = game_root / rel
                raw = src.read_bytes()
                digest = hashlib.sha256(raw).hexdigest()
                if digest != claimed:
                    raise ValueError(f"{aid} {lod} sha256 mismatch")
                existed = cas.has(digest)
                cas.put(
                    raw,
                    meta={
                        "path": rel,
                        "entity_id": aid,
                        "state": lod,
                        "provenance": dict(provenance or {}),
                    },
                )
                if not existed:
                    changed += 1
                ent.states[lod] = {"sha256": digest, "path": rel}
            imported.append(aid)
        return {
            "ok": True,
            "format": "boulderroll",
            "imported": imported,
            "count": len(imported),
            "bytes_changed": changed,
            "commit": changed > 0,
        }

    def export_pbd(
        self,
        *,
        project_root: Path,
        kinds: ProjectKinds,
        dest_root: Path,
        cas: ContentAddressedStore | None = None,
    ) -> dict[str, Any]:
        project_root = Path(project_root)
        dest_root = Path(dest_root)
        cas = cas or self.cas_factory.bind(project_root)
        assets_dir = dest_root / "Assets"
        if assets_dir.exists():
            shutil.rmtree(assets_dir)
        assets_dir.mkdir(parents=True)
        rows: list[dict[str, Any]] = []
        written: list[str] = []
        for eid in sorted(kinds.entities):
            ent = kinds.entities[eid]
            if ent.kind != "match3-piece":
                continue
            still = ent.states.get("still") or {}
            digest = still.get("sha256")
            if not digest:
                continue
            blob = cas.get(digest)
            if blob is None:
                raise FileNotFoundError(f"CAS miss {digest}")
            rel = still.get("path") or f"Assets/match3/{eid}.png"
            out = dest_root / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(blob)
            written.append(rel)
            row: dict[str, Any] = {
                "id": eid,
                "category": ent.kind,
                "file": rel.replace("\\", "/"),
                "sha256": digest,
                "status": ent.status,
                "tier": (ent.metadata or {}).get("tier"),
                "pixel_size": (ent.metadata or {}).get("size"),
            }
            strip = ent.states.get("strip") or {}
            if strip.get("sha256"):
                sblob = cas.get(strip["sha256"])
                if sblob:
                    srel = strip.get("path") or f"Assets/match3/{eid}-strip.png"
                    (dest_root / srel).parent.mkdir(parents=True, exist_ok=True)
                    (dest_root / srel).write_bytes(sblob)
                    written.append(srel)
                    row["strip"] = {
                        "file": srel.replace("\\", "/"),
                        "frames": strip.get("frames"),
                        "fps": strip.get("fps"),
                        "sha256": strip["sha256"],
                    }
            vector = ent.states.get("vector") or {}
            if vector.get("sha256"):
                vblob = cas.get(vector["sha256"])
                if vblob:
                    vrel = vector.get("path") or f"Assets/match3/{eid}.svg"
                    (dest_root / vrel).parent.mkdir(parents=True, exist_ok=True)
                    (dest_root / vrel).write_bytes(vblob)
                    written.append(vrel)
                    row["vector"] = {
                        "path": vrel.replace("\\", "/"),
                        "handmade": bool(vector.get("handmade")),
                    }
            rows.append(row)
        rows.sort(key=lambda r: r["id"])
        man = {"version": 1, "assets": rows}
        man_path = assets_dir / "manifest.json"
        man_path.write_text(
            json.dumps(man, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return {
            "ok": True,
            "dest": str(dest_root),
            "manifest": str(man_path),
            "asset_count": len(rows),
            "files": sorted(set([*written, "Assets/manifest.json"])),
        }

    def export_check(
        self,
        *,
        project_root: Path,
        kinds: ProjectKinds,
        game_root: Path,
        cas: ContentAddressedStore | None = None,
    ) -> dict[str, Any]:
        import tempfile

        tmp = Path(tempfile.mkdtemp(prefix="curioshelf-export-check-"))
        try:
            self.export_pbd(
                project_root=project_root, kinds=kinds, dest_root=tmp, cas=cas
            )
            drift: list[str] = []
            exp_man = json.loads(
                (tmp / "Assets" / "manifest.json").read_text(encoding="utf-8")
            )
            got_path = Path(game_root) / "Assets" / "manifest.json"
            if not got_path.is_file():
                return {
                    "ok": True,
                    "clean": False,
                    "drift": ["Assets/manifest.json (missing)"],
                    "code": 1,
                }
            got_man = json.loads(got_path.read_text(encoding="utf-8"))
            if json.dumps(exp_man, sort_keys=True) != json.dumps(
                got_man, sort_keys=True
            ):
                drift.append("Assets/manifest.json")
            for path in sorted((tmp / "Assets").rglob("*")):
                if not path.is_file() or path.name == "manifest.json":
                    continue
                rel = path.relative_to(tmp).as_posix()
                other = Path(game_root) / rel
                if not other.is_file():
                    drift.append(rel + " (missing)")
                    continue
                if path.read_bytes() != other.read_bytes():
                    drift.append(rel)
            # files only in game tree under Assets that export would delete
            for path in sorted((Path(game_root) / "Assets").rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(game_root).as_posix()
                if not (tmp / rel).is_file():
                    drift.append(rel + " (extra)")
            clean = not drift
            return {
                "ok": True,
                "clean": clean,
                "drift": drift,
                "code": 0 if clean else 1,
            }
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
