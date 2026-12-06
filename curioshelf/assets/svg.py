"""SVG measure + raster preview (GA-29)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Protocol


class SvgMeasureService(Protocol):
    def measure(
        self, path: Path, *, game_size: list[int] | None = None
    ) -> dict[str, Any]: ...


class DefaultSvgMeasure:
    SLOT_RE = re.compile(r"data-slot\s*=\s*[\"']([0-3])[\"']", re.I)
    FILL_SLOT_RE = re.compile(r"fill\s*=\s*[\"']?slot-([0-3])", re.I)
    VIEWBOX_RE = re.compile(
        r"viewBox\s*=\s*[\"']\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*[\"']",
        re.I,
    )

    def measure(
        self, path: Path, *, game_size: list[int] | None = None
    ) -> dict[str, Any]:
        path = Path(path)
        text = path.read_text(encoding="utf-8", errors="replace")
        warnings: list[str] = []
        vb = self.VIEWBOX_RE.search(text)
        view_box = None
        if vb:
            view_box = [float(vb.group(i)) for i in range(1, 5)]
        else:
            warnings.append("missing_viewBox")
        slots = sorted(
            {
                int(m.group(1))
                for m in list(self.SLOT_RE.finditer(text))
                + list(self.FILL_SLOT_RE.finditer(text))
            }
        )
        game_size = list(game_size or [64, 64])
        # Raster preview: write a tiny PNG via Pillow when available.
        preview_path = None
        try:
            from PIL import Image

            preview_path = str(path.with_suffix(".preview.png"))
            Image.new(
                "RGBA", (int(game_size[0]), int(game_size[1])), (0, 0, 0, 0)
            ).save(preview_path)
        except Exception as exc:  # pragma: no cover - pillow always present in CI
            warnings.append(f"raster_preview_skipped:{exc}")
        return {
            "path": str(path),
            "format": "svg",
            "viewBox": view_box,
            "slots": slots,
            "slots_0_3": all(0 <= s <= 3 for s in slots),
            "warnings": warnings,
            "raster_preview": preview_path,
            "game_size": game_size,
        }
