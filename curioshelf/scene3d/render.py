"""Pure-Pillow preview renderer for scene3d draw lists."""

from __future__ import annotations

import math
from typing import Any

from PIL import Image

from curioshelf.scene3d.geometry import Tri, project
from curioshelf.scene3d.model import MaterialSpec

LIGHT = ( -0.55, 0.35, 0.76 )
_ln = math.sqrt(sum(c * c for c in LIGHT)) or 1.0
LIGHT = (LIGHT[0] / _ln, LIGHT[1] / _ln, LIGHT[2] / _ln)
INK = (26, 24, 34)


class PreviewRenderer:
    def __init__(self, textures: dict[str, Image.Image] | None = None) -> None:
        # material_entity_id or slot → RGBA image
        self.textures = dict(textures or {})

    def render(
        self,
        tris: list[tuple[Tri, MaterialSpec, str | None]],
        *,
        size: int = 256,
        fill: float = 0.86,
    ) -> Image.Image:
        if not tris:
            return Image.new("RGBA", (size, size), (0, 0, 0, 0))

        projected: list[tuple[Tri, MaterialSpec, str | None, list[tuple[float, float, float]]]] = []
        xs: list[float] = []
        ys: list[float] = []
        for tri, mat, tex_key in tris:
            scr = [project(v) for v in tri.verts]
            projected.append((tri, mat, tex_key, scr))
            for sx, sy, _ in scr:
                xs.append(sx)
                ys.append(sy)
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        span = max(x1 - x0, y1 - y0) or 1.0
        k = size * fill / span
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0

        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        px = img.load()
        assert px is not None
        depth = [[-1e9] * size for _ in range(size)]

        for tri, mat, tex_key, scr in projected:
            pts = [
                ((s[0] - cx) * k + size / 2.0, (s[1] - cy) * k + size / 2.0, s[2])
                for s in scr
            ]
            self._raster_tri(px, depth, size, pts, tri, mat, tex_key)

        return img

    def _raster_tri(
        self,
        px: Any,
        depth: list[list[float]],
        size: int,
        pts: list[tuple[float, float, float]],
        tri: Tri,
        mat: MaterialSpec,
        tex_key: str | None,
    ) -> None:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        bx0 = max(math.floor(min(xs)), 0)
        bx1 = min(math.ceil(max(xs)), size - 1)
        by0 = max(math.floor(min(ys)), 0)
        by1 = min(math.ceil(max(ys)), size - 1)
        if bx1 < bx0 or by1 < by0:
            return
        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = pts
        den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(den) < 1e-9:
            return
        tex = self.textures.get(tex_key) if tex_key else None
        if tex is None and mat.texture_entity_id:
            tex = self.textures.get(mat.texture_entity_id)

        for py in range(int(by0), int(by1) + 1):
            for px_i in range(int(bx0), int(bx1) + 1):
                w0 = ((y1 - y2) * (px_i + 0.5 - x2) + (x2 - x1) * (py + 0.5 - y2)) / den
                w1 = ((y2 - y0) * (px_i + 0.5 - x2) + (x0 - x2) * (py + 0.5 - y2)) / den
                w2 = 1.0 - w0 - w1
                if w0 < -1e-6 or w1 < -1e-6 or w2 < -1e-6:
                    continue
                z = w0 * z0 + w1 * z1 + w2 * z2
                if z <= depth[py][px_i]:
                    continue
                depth[py][px_i] = z
                n = (
                    w0 * tri.normals[0][0]
                    + w1 * tri.normals[1][0]
                    + w2 * tri.normals[2][0],
                    w0 * tri.normals[0][1]
                    + w1 * tri.normals[1][1]
                    + w2 * tri.normals[2][1],
                    w0 * tri.normals[0][2]
                    + w1 * tri.normals[1][2]
                    + w2 * tri.normals[2][2],
                )
                nl = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) or 1.0
                n = (n[0] / nl, n[1] / nl, n[2] / nl)
                lam = max(0.0, n[0] * LIGHT[0] + n[1] * LIGHT[1] + n[2] * LIGHT[2])
                shade = 0.5 + 0.62 * lam
                if mat.shine:
                    # cheap specular
                    shade = shade + mat.shine * (lam**8) * 0.8
                shade = shade * (1.0 - mat.glow) + 1.15 * mat.glow

                r, g, b = self._sample(mat, tex, tri, w0, w1, w2)
                r = int(max(0, min(255, r * shade * mat.tint[0])))
                g = int(max(0, min(255, g * shade * mat.tint[1])))
                b = int(max(0, min(255, b * shade * mat.tint[2])))
                px[px_i, py] = (r, g, b, 255)

    def _sample(
        self,
        mat: MaterialSpec,
        tex: Image.Image | None,
        tri: Tri,
        w0: float,
        w1: float,
        w2: float,
    ) -> tuple[float, float, float]:
        if tex is None:
            return (float(mat.color[0]), float(mat.color[1]), float(mat.color[2]))
        u = w0 * tri.uvs[0][0] + w1 * tri.uvs[1][0] + w2 * tri.uvs[2][0]
        v = w0 * tri.uvs[0][1] + w1 * tri.uvs[1][1] + w2 * tri.uvs[2][1]
        tw, th = tex.size
        if mat.fit:
            xi = int(max(0, min(tw - 1, u * (tw - 1))))
            yi = int(max(0, min(th - 1, v * (th - 1))))
        else:
            U = w0 * tri.uvs[0][2] + w1 * tri.uvs[1][2] + w2 * tri.uvs[2][2]
            Vv = w0 * tri.uvs[0][3] + w1 * tri.uvs[1][3] + w2 * tri.uvs[2][3]
            rep = mat.repeat or 16.0
            xi = int(((u * U / rep) % 1.0) * (tw - 1))
            yi = int(((v * Vv / rep) % 1.0) * (th - 1))
            xi = max(0, min(tw - 1, xi))
            yi = max(0, min(th - 1, yi))
        pix = tex.convert("RGBA").getpixel((xi, yi))
        assert isinstance(pix, tuple)
        return (float(pix[0]), float(pix[1]), float(pix[2]))
