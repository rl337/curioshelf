"""Model-agnostic raster generation params + injectable image-model profiles.

Callers speak bindings + optional overrides (prompt/seed/source/denoise).
Profiles own Comfy graph shape and weights (Qwen, SDXL checkpoint, …).
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from curioshelf.project_kinds import ProjectKinds


@dataclass
class RasterGenParams:
    """Resolved, model-agnostic inputs to an image-model profile."""

    prompt: str
    seed: int
    width: int
    height: int
    negative: str
    mode: str = "txt2img"  # txt2img | img2img
    prefix: str = "curioshelf"
    source_image: str | None = None  # Comfy LoadImage name or local hint
    denoise: float | None = None
    steps: int | None = None
    profile_id: str = ""
    template_id: str | None = None
    entity_id: str | None = None
    state: str | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


class ImageModelProfile(Protocol):
    """One loaded image model / Comfy graph family."""

    id: str

    def model_filename(self) -> str:
        """Primary weight filename recorded on artifacts."""
        ...

    def default_negative(self) -> str: ...

    def default_size(self) -> tuple[int, int]: ...

    def build_graph(self, params: RasterGenParams) -> dict[str, Any]:
        """Return a ComfyUI API-format prompt graph."""
        ...


class ImageModelRegistry:
    """Injected map of profile_id → ImageModelProfile."""

    def __init__(self, profiles: list[ImageModelProfile] | None = None) -> None:
        self._profiles: dict[str, ImageModelProfile] = {}
        for p in profiles or []:
            self.register(p)

    def register(self, profile: ImageModelProfile) -> None:
        self._profiles[profile.id] = profile

    def get(self, profile_id: str) -> ImageModelProfile | None:
        return self._profiles.get(profile_id)

    def require(self, profile_id: str) -> ImageModelProfile:
        p = self.get(profile_id)
        if p is None:
            known = ", ".join(sorted(self._profiles)) or "(none)"
            raise KeyError(f"unknown image model profile {profile_id!r}; known: {known}")
        return p

    def ids(self) -> list[str]:
        return sorted(self._profiles)


def resolve_raster_params(
    *,
    template: dict[str, Any],
    template_id: str,
    profile: ImageModelProfile,
    params: dict[str, Any] | None = None,
    kinds: ProjectKinds | None = None,
    entity_id: str | None = None,
    state: str | None = None,
    run_id: str | None = None,
) -> RasterGenParams:
    """Fill RasterGenParams from template + kind/entity data; caller overrides win."""
    override = dict(params or {})
    ent = None
    if kinds is not None and entity_id:
        ent = kinds.entities.get(entity_id)

    width, height = _resolve_size(template, profile, override, kinds, ent, state)
    prompt = _resolve_prompt(template, override, ent)
    seed = _resolve_seed(template, override, ent, entity_id, state)
    negative = str(
        override.get("negative")
        or template.get("negative")
        or profile.default_negative()
    )
    source = override.get("source") or override.get("source_image")
    mode = str(override.get("mode") or template.get("mode") or ("img2img" if source else "txt2img"))
    i2i = dict(template.get("img2img") or {})
    denoise = override.get("denoise")
    if denoise is None and mode == "img2img":
        denoise = i2i.get("denoise")
    steps = override.get("steps")
    if steps is None and mode == "img2img":
        steps = i2i.get("steps")

    prefix = str(
        override.get("prefix")
        or _default_prefix(run_id, entity_id, state, template_id)
    )
    profile_id = str(
        override.get("profile")
        or template.get("profile")
        or profile.id
    )

    return RasterGenParams(
        prompt=prompt,
        seed=int(seed),
        width=int(width),
        height=int(height),
        negative=negative,
        mode=mode,
        prefix=prefix,
        source_image=str(source) if source else None,
        denoise=float(denoise) if denoise is not None else None,
        steps=int(steps) if steps is not None else None,
        profile_id=profile_id,
        template_id=template_id,
        entity_id=entity_id,
        state=state,
        extras={
            k: v
            for k, v in override.items()
            if k
            not in {
                "prompt",
                "seed",
                "width",
                "height",
                "negative",
                "mode",
                "source",
                "source_image",
                "denoise",
                "steps",
                "prefix",
                "profile",
                "entity_id",
                "state",
                "run_id",
            }
        },
    )


def _default_prefix(
    run_id: str | None,
    entity_id: str | None,
    state: str | None,
    template_id: str,
) -> str:
    parts = [p for p in (run_id, entity_id, state) if p]
    return "/".join(parts) if parts else f"curioshelf/{template_id}"


def _resolve_size(
    template: dict[str, Any],
    profile: ImageModelProfile,
    override: dict[str, Any],
    kinds: ProjectKinds | None,
    ent: Any,
    state: str | None,
) -> tuple[int, int]:
    if override.get("width") and override.get("height"):
        return int(override["width"]), int(override["height"])
    if override.get("size"):
        s = override["size"]
        return int(s[0]), int(s[1])
    if template.get("size"):
        s = template["size"]
        return int(s[0]), int(s[1])
    if ent is not None:
        meta = ent.metadata or {}
        if meta.get("size"):
            s = meta["size"]
            return int(s[0]), int(s[1])
        if meta.get("pixel_size"):
            s = meta["pixel_size"]
            return int(s[0]), int(s[1])
    if kinds is not None and ent is not None and state:
        tmpl = kinds.templates.get(ent.kind) or {}
        for req in tmpl.get("required_states") or []:
            if req.get("name") != state:
                continue
            media = req.get("media") or {}
            if media.get("width") and media.get("height"):
                return int(media["width"]), int(media["height"])
    return profile.default_size()


def _resolve_prompt(
    template: dict[str, Any],
    override: dict[str, Any],
    ent: Any,
) -> str:
    if override.get("prompt"):
        return str(override["prompt"])
    if ent is not None and (ent.metadata or {}).get("prompt"):
        return str(ent.metadata["prompt"])
    fmt = template.get("prompt_template") or template.get("prompt")
    if fmt:
        ctx = {
            "id": getattr(ent, "id", "") if ent else "",
            "name": getattr(ent, "name", "") if ent else "",
            "kind": getattr(ent, "kind", "") if ent else "",
            "recipe": ((ent.metadata or {}).get("recipe") if ent else None) or "",
            **dict((ent.metadata or {}) if ent else {}),
        }
        try:
            return str(fmt).format(**ctx)
        except (KeyError, ValueError):
            return str(fmt)
    return str(template.get("id") or "raster")


def _resolve_seed(
    template: dict[str, Any],
    override: dict[str, Any],
    ent: Any,
    entity_id: str | None,
    state: str | None,
) -> int:
    if override.get("seed") is not None:
        return int(override["seed"])
    if ent is not None and (ent.metadata or {}).get("seed") is not None:
        return int(ent.metadata["seed"])
    recipe = ""
    if ent is not None:
        recipe = str((ent.metadata or {}).get("recipe") or ent.id)
    basis = f"{recipe}|{entity_id or ''}|{state or ''}|{template.get('id') or ''}"
    digest = hashlib.sha256(basis.encode()).hexdigest()
    return int(digest[:8], 16)
