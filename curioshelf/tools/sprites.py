"""Sprite generation tools — product functions over ``sprite_generators``."""

from __future__ import annotations

import contextlib
import io
from pathlib import Path
from typing import Any

from curioshelf.cms.spec import Arg, Result
from curioshelf.sprite_generators import SpriteGenerator, StickFigurePlugin
from curioshelf.sprite_generators.plugins.stick_figure import StickFigureSprite
from curioshelf.tools.registry import tool


def _default_generator() -> SpriteGenerator:
    gen = SpriteGenerator()
    gen.register_plugin(StickFigurePlugin())
    return gen


@tool(
    "sprites.list_plugins",
    "list registered sprite plugins and their animations/colors",
    group="sprites",
)
def sprites_list_plugins() -> Result:
    plugin = StickFigurePlugin()
    data = {
        "plugins": [
            {
                "name": plugin.name,
                "animations": plugin.get_animation_types(),
                "colors": plugin.get_color_variations(),
            }
        ]
    }
    return Result(
        data=data,
        out=[f"{plugin.name}: {len(plugin.get_animation_types())} animations"],
    )


@tool(
    "sprites.generate_samples",
    "generate individual SVG sample frames (walk/stop/speed/jump)",
    Arg("output_dir", help="directory for animation folders"),
    Arg("count", type=int, default=4, help="frames per animation"),
    Arg("width", type=int, default=64),
    Arg("height", type=int, default=64),
    Arg("color", default="black", help="stick-figure color name"),
    group="sprites",
)
def sprites_generate_samples(
    *,
    output_dir: str | None,
    count: int,
    width: int,
    height: int,
    color: str,
) -> Result:
    if not output_dir:
        return Result(code=2, data={"kind": "usage"}, err=["output_dir required"])
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    animations = {
        "walk": "generate_walk_cycle",
        "stopping": "generate_stopping_cycle",
        "speeding_up": "generate_speeding_up_cycle",
        "jumping": "generate_jumping_cycle",
    }
    sprite = StickFigureSprite(width, height, color)
    files: list[str] = []
    for anim_name, method in animations.items():
        anim_dir = out / anim_name
        anim_dir.mkdir(parents=True, exist_ok=True)
        frames = getattr(sprite, method)(count)
        for idx, frame in enumerate(frames):
            path = anim_dir / f"{anim_name}_{idx:03d}.svg"
            path.write_text(frame, encoding="utf-8")
            files.append(str(path))

    readme = out / "README.md"
    readme.write_text(
        f"# Sample sprites\n\ncolor={color} size={width}x{height} frames={count}\n",
        encoding="utf-8",
    )
    data = {
        "output_dir": str(out),
        "color": color,
        "width": width,
        "height": height,
        "frames_per_animation": count,
        "animations": list(animations),
        "files": files,
        "file_count": len(files),
        "readme": str(readme),
    }
    return Result(data=data, out=[f"wrote {len(files)} frames under {out}"])


@tool(
    "sprites.generate_sheet",
    "generate a combined SVG sprite sheet + metadata JSON",
    Arg("output_dir", help="directory for sprite_sheet.svg + sprite_metadata.json"),
    Arg("frames_per_animation", type=int, default=4),
    Arg("sprite_width", type=int, default=64),
    Arg("sprite_height", type=int, default=64),
    group="sprites",
)
def sprites_generate_sheet(
    *,
    output_dir: str | None,
    frames_per_animation: int,
    sprite_width: int,
    sprite_height: int,
) -> Result:
    if not output_dir:
        return Result(code=2, data={"kind": "usage"}, err=["output_dir required"])
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    gen = _default_generator()
    # SpriteGenerator prints progress; keep harness/HTTP quiet.
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        gen.generate_sprite_sheet(
            output_dir=str(out),
            frames_per_animation=frames_per_animation,
            sprite_width=sprite_width,
            sprite_height=sprite_height,
        )
    svg = out / "sprite_sheet.svg"
    meta = out / "sprite_metadata.json"
    data: dict[str, Any] = {
        "output_dir": str(out),
        "sprite_sheet": str(svg) if svg.is_file() else None,
        "metadata": str(meta) if meta.is_file() else None,
        "frames_per_animation": frames_per_animation,
        "sprite_width": sprite_width,
        "sprite_height": sprite_height,
        "exists": svg.is_file() and meta.is_file(),
    }
    if not data["exists"]:
        return Result(
            code=1, data=data, err=["sprite sheet files missing after generate"]
        )
    return Result(data=data, out=[f"sprite sheet at {svg}"])
