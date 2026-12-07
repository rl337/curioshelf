"""Build draw lists from mesh / textured_mesh / compound specs."""

from __future__ import annotations

import math
from dataclasses import dataclass

from curioshelf.scene3d.model import MeshSpec, Transform


@dataclass
class Tri:
    """One screen-space triangle with material slot + UVs."""

    verts: list[tuple[float, float, float]]  # 3 xyz
    normals: list[tuple[float, float, float]]
    uvs: list[tuple[float, float, float, float]]  # u, v, Usize, Vsize
    slot: str


def _rot_matrix(yaw: float, pitch: float, roll: float) -> list[list[float]]:
    a, b, g = (math.radians(v) for v in (yaw, pitch, roll))
    ca, sa = math.cos(a), math.sin(a)
    cb, sb = math.cos(b), math.sin(b)
    cg, sg = math.cos(g), math.sin(g)
    # Rz @ Rx @ Ry
    rz = [[ca, -sa, 0], [sa, ca, 0], [0, 0, 1]]
    rx = [[1, 0, 0], [0, cb, -sb], [0, sb, cb]]
    ry = [[cg, 0, sg], [0, 1, 0], [-sg, 0, cg]]
    return _mmul(_mmul(rz, rx), ry)


def _mmul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    out = [[0.0] * 3 for _ in range(3)]
    for i in range(3):
        for j in range(3):
            out[i][j] = a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j]
    return out


def _xform(
    p: tuple[float, float, float],
    xf: Transform,
) -> tuple[float, float, float]:
    x, y, z = p[0] * xf.scale[0], p[1] * xf.scale[1], p[2] * xf.scale[2]
    r = _rot_matrix(*xf.rotate_deg)
    xr = r[0][0] * x + r[0][1] * y + r[0][2] * z
    yr = r[1][0] * x + r[1][1] * y + r[1][2] * z
    zr = r[2][0] * x + r[2][1] * y + r[2][2] * z
    return (xr + xf.translate[0], yr + xf.translate[1], zr + xf.translate[2])


def _nxform(n: tuple[float, float, float], xf: Transform) -> tuple[float, float, float]:
    # normals: rotate only (ignore non-uniform scale for preview)
    r = _rot_matrix(*xf.rotate_deg)
    x, y, z = n
    xr = r[0][0] * x + r[0][1] * y + r[0][2] * z
    yr = r[1][0] * x + r[1][1] * y + r[1][2] * z
    zr = r[2][0] * x + r[2][1] * y + r[2][2] * z
    length = math.sqrt(xr * xr + yr * yr + zr * zr) or 1.0
    return (xr / length, yr / length, zr / length)


def build_box_tris(spec: MeshSpec, xf: Transform | None = None) -> list[Tri]:
    xf = xf or Transform()
    w, d, h = spec.size
    x0, x1 = -w / 2, w / 2
    y0, y1 = -d / 2, d / 2
    faces = {
        "top": (
            [(x0, y1, h), (x1, y1, h), (x1, y0, h), (x0, y0, h)],
            (0.0, 0.0, 1.0),
            (w, d),
        ),
        "bottom": (
            [(x0, y0, 0.0), (x1, y0, 0.0), (x1, y1, 0.0), (x0, y1, 0.0)],
            (0.0, 0.0, -1.0),
            (w, d),
        ),
        "front": (
            [(x0, y1, 0.0), (x1, y1, 0.0), (x1, y1, h), (x0, y1, h)],
            (0.0, 1.0, 0.0),
            (w, h),
        ),
        "back": (
            [(x1, y0, 0.0), (x0, y0, 0.0), (x0, y0, h), (x1, y0, h)],
            (0.0, -1.0, 0.0),
            (w, h),
        ),
        "right": (
            [(x1, y1, 0.0), (x1, y0, 0.0), (x1, y0, h), (x1, y1, h)],
            (1.0, 0.0, 0.0),
            (d, h),
        ),
        "left": (
            [(x0, y0, 0.0), (x0, y1, 0.0), (x0, y1, h), (x0, y0, h)],
            (-1.0, 0.0, 0.0),
            (d, h),
        ),
    }
    out: list[Tri] = []
    for face, (corners, normal, (U, V)) in faces.items():
        slot = spec.slots.get(face, face)
        uv_base = [(0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0)]
        if face == "top":
            uv_base = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
        uvs = [(u, v, U, V) for u, v in uv_base]
        pts = [_xform(c, xf) for c in corners]
        n = _nxform(normal, xf)
        # two tris
        for i0, i1, i2 in ((0, 1, 2), (0, 2, 3)):
            out.append(
                Tri(
                    verts=[pts[i0], pts[i1], pts[i2]],
                    normals=[n, n, n],
                    uvs=[uvs[i0], uvs[i1], uvs[i2]],
                    slot=slot,
                )
            )
    return out


def build_swatch_tris(xf: Transform | None = None) -> list[Tri]:
    """Flat card facing the camera-ish for material-only preview."""
    xf = xf or Transform()
    corners = [(-8.0, 0.0, 0.0), (8.0, 0.0, 0.0), (8.0, 0.0, 16.0), (-8.0, 0.0, 16.0)]
    n = (0.0, 1.0, 0.0)
    uvs = [(0.0, 1.0, 16.0, 16.0), (1.0, 1.0, 16.0, 16.0), (1.0, 0.0, 16.0, 16.0), (0.0, 0.0, 16.0, 16.0)]
    pts = [_xform(c, xf) for c in corners]
    nn = _nxform(n, xf)
    out: list[Tri] = []
    for i0, i1, i2 in ((0, 1, 2), (0, 2, 3)):
        out.append(
            Tri(
                verts=[pts[i0], pts[i1], pts[i2]],
                normals=[nn, nn, nn],
                uvs=[uvs[i0], uvs[i1], uvs[i2]],
                slot="swatch",
            )
        )
    return out


def compose_transforms(parent: Transform, child: Transform) -> Transform:
    # Simplified: scale child, rotate by parent then child, translate.
    sx = parent.scale[0] * child.scale[0]
    sy = parent.scale[1] * child.scale[1]
    sz = parent.scale[2] * child.scale[2]
    # apply parent rotation to child translation
    ct = _xform(child.translate, Transform(rotate_deg=parent.rotate_deg, scale=parent.scale))
    tx = parent.translate[0] + ct[0]
    ty = parent.translate[1] + ct[1]
    tz = parent.translate[2] + ct[2]
    ry = (
        parent.rotate_deg[0] + child.rotate_deg[0],
        parent.rotate_deg[1] + child.rotate_deg[1],
        parent.rotate_deg[2] + child.rotate_deg[2],
    )
    return Transform(translate=(tx, ty, tz), rotate_deg=ry, scale=(sx, sy, sz))


def project(
    p: tuple[float, float, float],
    *,
    pitch: float = 36.0,
    turn: float = 30.0,
) -> tuple[float, float, float]:
    """Three-quarter orthographic-ish projection → (sx, sy, depth)."""
    # camera looks from +y toward origin, pitched and turned
    T, Pp = math.radians(turn), math.radians(pitch)
    # rotate world opposite to camera
    x, y, z = p
    # yaw around z
    ca, sa = math.cos(-T), math.sin(-T)
    x1, y1 = ca * x - sa * y, sa * x + ca * y
    # pitch around x
    cb, sb = math.cos(-Pp), math.sin(-Pp)
    y2, z2 = cb * y1 - sb * z, sb * y1 + cb * z
    return (x1, z2, y2)  # screen x, screen y (up), depth
