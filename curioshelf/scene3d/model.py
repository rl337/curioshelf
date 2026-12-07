"""Scene graph specs — material, mesh, textured_mesh, compound.

Textures are ordinary raster cells (CAS tips). Materials bind a texture (or flat
colour) with shading params. Meshes own geometry + UV slot names. Textured meshes
resolve materials onto slots. Compounds group textured meshes (or nested compounds)
with local transforms — how PBD assembles pieces into the pod.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

KIND_MATERIAL = "material"
KIND_MESH = "mesh"
KIND_TEXTURED_MESH = "textured_mesh"
KIND_COMPOUND = "compound"

SCENE_KINDS = (KIND_MATERIAL, KIND_MESH, KIND_TEXTURED_MESH, KIND_COMPOUND)


@dataclass
class Transform:
    translate: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotate_deg: tuple[float, float, float] = (0.0, 0.0, 0.0)  # yaw, pitch, roll
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0)

    def as_dict(self) -> dict[str, Any]:
        return {
            "translate": list(self.translate),
            "rotate_deg": list(self.rotate_deg),
            "scale": list(self.scale),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Transform:
        if not data:
            return cls()
        t = data.get("translate") or (0, 0, 0)
        r = data.get("rotate_deg") or (0, 0, 0)
        s = data.get("scale") or (1, 1, 1)
        return cls(
            translate=(float(t[0]), float(t[1]), float(t[2])),
            rotate_deg=(float(r[0]), float(r[1]), float(r[2])),
            scale=(float(s[0]), float(s[1]), float(s[2])),
        )


@dataclass
class MaterialSpec:
    texture_entity_id: str | None = None
    color: tuple[int, int, int] = (150, 150, 160)
    tint: tuple[float, float, float] = (1.0, 1.0, 1.0)
    repeat: float = 16.0
    fit: bool = False
    glow: float = 0.0
    shine: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["color"] = list(self.color)
        out["tint"] = list(self.tint)
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> MaterialSpec:
        data = dict(data or {})
        c = data.get("color") or (150, 150, 160)
        t = data.get("tint") or (1.0, 1.0, 1.0)
        return cls(
            texture_entity_id=data.get("texture_entity_id"),
            color=(int(c[0]), int(c[1]), int(c[2])),
            tint=(float(t[0]), float(t[1]), float(t[2])),
            repeat=float(data.get("repeat") or 16.0),
            fit=bool(data.get("fit") or False),
            glow=float(data.get("glow") or 0.0),
            shine=float(data.get("shine") or 0.0),
        )


@dataclass
class MeshSpec:
    """Procedural mesh for now — box with named face slots."""

    primitive: str = "box"
    size: tuple[float, float, float] = (20.0, 12.0, 8.0)  # w, d, h
    # face → default material slot name
    slots: dict[str, str] = field(
        default_factory=lambda: {
            "top": "top",
            "bottom": "bottom",
            "front": "side",
            "back": "side",
            "left": "side",
            "right": "side",
        }
    )

    def as_dict(self) -> dict[str, Any]:
        return {
            "primitive": self.primitive,
            "size": list(self.size),
            "slots": dict(self.slots),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> MeshSpec:
        data = dict(data or {})
        s = data.get("size") or (20, 12, 8)
        return cls(
            primitive=str(data.get("primitive") or "box"),
            size=(float(s[0]), float(s[1]), float(s[2])),
            slots=dict(data.get("slots") or cls().slots),
        )


@dataclass
class TexturedMeshSpec:
    mesh_id: str
    materials: dict[str, str] = field(default_factory=dict)  # slot → material entity id

    def as_dict(self) -> dict[str, Any]:
        return {"mesh_id": self.mesh_id, "materials": dict(self.materials)}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> TexturedMeshSpec:
        data = dict(data or {})
        return cls(
            mesh_id=str(data.get("mesh_id") or ""),
            materials={str(k): str(v) for k, v in dict(data.get("materials") or {}).items()},
        )


@dataclass
class CompoundChild:
    entity_id: str
    transform: Transform = field(default_factory=Transform)

    def as_dict(self) -> dict[str, Any]:
        return {"entity_id": self.entity_id, "transform": self.transform.as_dict()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CompoundChild:
        return cls(
            entity_id=str(data["entity_id"]),
            transform=Transform.from_dict(data.get("transform")),
        )


@dataclass
class CompoundSpec:
    children: list[CompoundChild] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"children": [c.as_dict() for c in self.children]}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CompoundSpec:
        data = dict(data or {})
        kids = [CompoundChild.from_dict(c) for c in (data.get("children") or [])]
        return cls(children=kids)


DEFAULT_KIND_TEMPLATES: dict[str, Any] = {
    KIND_MATERIAL: {
        "id": KIND_MATERIAL,
        "label": "Materials",
        "required_states": [{"name": "preview", "media": {"type": "png", "width": 128, "height": 128}}],
        "metadata_keys": [
            "texture_entity_id",
            "color",
            "tint",
            "repeat",
            "fit",
            "glow",
            "shine",
        ],
    },
    KIND_MESH: {
        "id": KIND_MESH,
        "label": "Meshes",
        "required_states": [{"name": "preview", "media": {"type": "png", "width": 256, "height": 256}}],
        "metadata_keys": ["primitive", "size", "slots"],
    },
    KIND_TEXTURED_MESH: {
        "id": KIND_TEXTURED_MESH,
        "label": "Textured meshes",
        "required_states": [{"name": "preview", "media": {"type": "png", "width": 256, "height": 256}}],
        "metadata_keys": ["mesh_id", "materials"],
    },
    KIND_COMPOUND: {
        "id": KIND_COMPOUND,
        "label": "Compounds",
        "required_states": [{"name": "preview", "media": {"type": "png", "width": 256, "height": 256}}],
        "metadata_keys": ["children"],
    },
}
