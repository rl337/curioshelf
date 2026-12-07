"""Scene3D product service — materials, meshes, textured meshes, compounds, previews."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Protocol

from PIL import Image

from curioshelf.assets.binding import (
    ArtifactCommitService,
    AssetBinding,
    DefaultArtifactCommitService,
)
from curioshelf.assets.cas import ContentAddressedStore, FilesystemCas
from curioshelf.project_kinds import ProjectKinds
from curioshelf.scene3d.geometry import (
    Tri,
    build_box_tris,
    build_swatch_tris,
    compose_transforms,
)
from curioshelf.scene3d.model import (
    DEFAULT_KIND_TEMPLATES,
    KIND_COMPOUND,
    KIND_MATERIAL,
    KIND_MESH,
    KIND_TEXTURED_MESH,
    CompoundChild,
    CompoundSpec,
    MaterialSpec,
    MeshSpec,
    TexturedMeshSpec,
    Transform,
)
from curioshelf.scene3d.render import PreviewRenderer


class Scene3DService(Protocol):
    def ensure_kinds(self, kinds: ProjectKinds) -> dict[str, Any]: ...

    def create_material(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        name: str | None = None,
        spec: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def create_mesh(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        name: str | None = None,
        spec: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def create_textured_mesh(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        mesh_id: str,
        materials: dict[str, str] | None = None,
        name: str | None = None,
    ) -> dict[str, Any]: ...

    def create_compound(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        children: list[dict[str, Any]],
        name: str | None = None,
    ) -> dict[str, Any]: ...

    def render_preview(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        entity_id: str,
        size: int = 256,
        state: str = "preview",
        run_id: str | None = None,
    ) -> dict[str, Any]: ...


class DefaultScene3DService:
    def __init__(self, commit: ArtifactCommitService | None = None) -> None:
        self.commit = commit or DefaultArtifactCommitService()

    def ensure_kinds(self, kinds: ProjectKinds) -> dict[str, Any]:
        added = []
        for kid, tmpl in DEFAULT_KIND_TEMPLATES.items():
            if kid not in kinds.templates:
                kinds.register_templates({kid: tmpl})
                added.append(kid)
        return {"ok": True, "added": added, "kinds": list(DEFAULT_KIND_TEMPLATES)}

    def create_material(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        name: str | None = None,
        spec: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.ensure_kinds(kinds)
        ms = MaterialSpec.from_dict(spec)
        return self._create(
            kinds,
            kind=KIND_MATERIAL,
            entity_id=entity_id,
            name=name or entity_id,
            metadata=ms.as_dict(),
        )

    def create_mesh(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        name: str | None = None,
        spec: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.ensure_kinds(kinds)
        ms = MeshSpec.from_dict(spec)
        return self._create(
            kinds,
            kind=KIND_MESH,
            entity_id=entity_id,
            name=name or entity_id,
            metadata=ms.as_dict(),
        )

    def create_textured_mesh(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        mesh_id: str,
        materials: dict[str, str] | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        self.ensure_kinds(kinds)
        if mesh_id not in kinds.entities:
            return {"ok": False, "error": f"unknown mesh {mesh_id}"}
        if kinds.entities[mesh_id].kind != KIND_MESH:
            return {"ok": False, "error": f"{mesh_id} is not a mesh"}
        ts = TexturedMeshSpec(mesh_id=mesh_id, materials=dict(materials or {}))
        return self._create(
            kinds,
            kind=KIND_TEXTURED_MESH,
            entity_id=entity_id,
            name=name or entity_id,
            metadata=ts.as_dict(),
        )

    def create_compound(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        children: list[dict[str, Any]],
        name: str | None = None,
    ) -> dict[str, Any]:
        self.ensure_kinds(kinds)
        for ch in children:
            cid = ch.get("entity_id")
            if not cid or cid not in kinds.entities:
                return {"ok": False, "error": f"unknown child {cid}"}
            k = kinds.entities[cid].kind
            if k not in {KIND_TEXTURED_MESH, KIND_COMPOUND, KIND_MESH}:
                return {
                    "ok": False,
                    "error": f"child {cid} kind {k} cannot be compounded",
                }
        cs = CompoundSpec(
            children=[CompoundChild.from_dict(c) for c in children],
        )
        return self._create(
            kinds,
            kind=KIND_COMPOUND,
            entity_id=entity_id,
            name=name or entity_id,
            metadata=cs.as_dict(),
        )

    def render_preview(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        entity_id: str,
        size: int = 256,
        state: str = "preview",
        run_id: str | None = None,
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        if ent.kind not in {
            KIND_MATERIAL,
            KIND_MESH,
            KIND_TEXTURED_MESH,
            KIND_COMPOUND,
        }:
            return {
                "ok": False,
                "error": f"entity kind {ent.kind} has no scene3d preview",
            }

        textures = self._load_textures(kinds, cas, project_root)
        draw = self._draw_list(kinds, entity_id, Transform())
        if not draw:
            return {"ok": False, "error": f"nothing to draw for {entity_id}"}

        renderer = PreviewRenderer(textures=textures)
        # For material-only, prefer smaller default
        use_size = 128 if ent.kind == KIND_MATERIAL and size == 256 else size
        image = renderer.render(draw, size=use_size)
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        png = buf.getvalue()

        binding = AssetBinding(
            entity_id=entity_id,
            state=state,
            kind=ent.kind,
            run_id=run_id,
            role="tip",
            tool="scene3d.render_preview",
        )
        committed = self.commit.commit_artifact(
            kinds,
            cas,
            project_root=project_root,
            binding=binding,
            data=png,
            provenance={
                "source": "scene3d.render_preview",
                "kind": ent.kind,
                "size": use_size,
                "tri_count": len(draw),
            },
            suffix=".png",
        )
        if not committed.get("ok"):
            return committed
        # Studio preview chrome
        committed["preview"] = {
            "entity_id": entity_id,
            "kind": ent.kind,
            "width": use_size,
            "height": use_size,
            "tri_count": len(draw),
            "sha256": committed.get("sha256"),
        }
        committed["acquire"] = "render_preview"
        return committed

    def _create(
        self,
        kinds: ProjectKinds,
        *,
        kind: str,
        entity_id: str,
        name: str,
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        if entity_id in kinds.entities:
            ent = kinds.entities[entity_id]
            if ent.kind != kind:
                return {"ok": False, "error": f"{entity_id} exists as {ent.kind}"}
            ent.metadata.update(metadata)
            ent.name = name
        else:
            ent = kinds.create_entity(
                kind=kind, entity_id=entity_id, name=name, metadata=metadata
            )
        return {
            "ok": True,
            "entity_id": ent.id,
            "kind": ent.kind,
            "name": ent.name,
            "metadata": dict(ent.metadata),
        }

    def _load_textures(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        project_root: Path,
    ) -> dict[str, Image.Image]:
        bound = cas.bind(project_root) if isinstance(cas, FilesystemCas) else cas
        out: dict[str, Image.Image] = {}
        for ent in kinds.entities.values():
            digest = None
            # material.texture_entity_id → that entity's tip
            # also allow any entity with still/tip raster as texture source
            for st in ("still", "preview", "tip"):
                slot = ent.states.get(st)
                if isinstance(slot, dict):
                    tip = slot.get("tip") if isinstance(slot.get("tip"), dict) else None
                    digest = (tip or {}).get("sha256") or slot.get("sha256")
                    if digest:
                        break
            if not digest:
                continue
            blob = bound.get(str(digest))
            if not blob:
                continue
            try:
                out[ent.id] = Image.open(io.BytesIO(blob)).convert("RGBA")
            except Exception:
                continue
        return out

    def _draw_list(
        self,
        kinds: ProjectKinds,
        entity_id: str,
        xf: Transform,
        *,
        _stack: set[str] | None = None,
    ) -> list[tuple[Tri, MaterialSpec, str | None]]:
        stack = _stack or set()
        if entity_id in stack:
            return []
        stack = set(stack)
        stack.add(entity_id)
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return []

        if ent.kind == KIND_MATERIAL:
            mat = MaterialSpec.from_dict(ent.metadata)
            return [
                (t, mat, mat.texture_entity_id)
                for t in build_swatch_tris(xf)
            ]

        if ent.kind == KIND_MESH:
            mesh = MeshSpec.from_dict(ent.metadata)
            # untextured: flat grey per slot
            default = MaterialSpec(color=(160, 164, 172), shine=0.2)
            return [(t, default, None) for t in build_box_tris(mesh, xf)]

        if ent.kind == KIND_TEXTURED_MESH:
            ts = TexturedMeshSpec.from_dict(ent.metadata)
            mesh_ent = kinds.entities.get(ts.mesh_id)
            if mesh_ent is None:
                return []
            mesh = MeshSpec.from_dict(mesh_ent.metadata)
            tris = build_box_tris(mesh, xf)
            out: list[tuple[Tri, MaterialSpec, str | None]] = []
            for t in tris:
                mid = ts.materials.get(t.slot) or ts.materials.get("side")
                if mid and mid in kinds.entities:
                    mat = MaterialSpec.from_dict(kinds.entities[mid].metadata)
                    tex_key = mat.texture_entity_id
                else:
                    mat = MaterialSpec(color=(140, 144, 150))
                    tex_key = None
                out.append((t, mat, tex_key))
            return out

        if ent.kind == KIND_COMPOUND:
            cs = CompoundSpec.from_dict(ent.metadata)
            out = []
            for child in cs.children:
                child_xf = compose_transforms(xf, child.transform)
                out.extend(
                    self._draw_list(
                        kinds, child.entity_id, child_xf, _stack=stack
                    )
                )
            return out

        return []
