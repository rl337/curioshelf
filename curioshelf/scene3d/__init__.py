"""Scene3D — materials, meshes, textured meshes, compounds, preview render."""

from curioshelf.scene3d.model import (
    DEFAULT_KIND_TEMPLATES,
    KIND_COMPOUND,
    KIND_MATERIAL,
    KIND_MESH,
    KIND_TEXTURED_MESH,
    CompoundSpec,
    MaterialSpec,
    MeshSpec,
    TexturedMeshSpec,
    Transform,
)
from curioshelf.scene3d.service import DefaultScene3DService, Scene3DService

__all__ = [
    "DEFAULT_KIND_TEMPLATES",
    "KIND_COMPOUND",
    "KIND_MATERIAL",
    "KIND_MESH",
    "KIND_TEXTURED_MESH",
    "CompoundSpec",
    "DefaultScene3DService",
    "MaterialSpec",
    "MeshSpec",
    "Scene3DService",
    "TexturedMeshSpec",
    "Transform",
]
