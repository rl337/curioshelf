"""PNG / sprite-strip measurement (GA-03) — injectable."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol


class ImageMeasureService(Protocol):
    def measure(self, path: Path, *, frames: int | None = None) -> dict[str, Any]: ...


class PillowImageMeasure:
    """Measure raster images with Pillow (pixel size, alpha, bbox, strip frames)."""

    def measure(self, path: Path, *, frames: int | None = None) -> dict[str, Any]:
        from PIL import Image

        path = Path(path)
        with Image.open(path) as im:
            im = im.convert("RGBA")
            width, height = im.size
            alpha = "A" in im.getbands()
            bbox = im.getbbox()  # non-transparent bbox
            frame_count = frames
            frame_size = None
            if frames and frames > 1 and width % frames == 0:
                frame_size = [width // frames, height]
                frame_count = frames
            elif height == width and width > height:
                pass
            record = {
                "path": str(path),
                "width": width,
                "height": height,
                "pixel_size": [width, height],
                "alpha": alpha,
                "non_transparent_bbox": list(bbox) if bbox else None,
                "frame_count": frame_count,
                "frame_size": frame_size,
                "format": im.format or path.suffix.lstrip(".").lower() or "png",
            }
        return record
