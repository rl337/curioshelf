"""Asset binding + commit — associate acquired bytes with project cells.

Acquisition (upload, generate, join, attach) is orthogonal to binding
(project / run / entity / state / kind / role). Every durable tip goes through
``commit_artifact`` so Pale Blue Dot (and other hosts) share one associate path.
"""

from __future__ import annotations

import io
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from curioshelf.assets.cas import ContentAddressedStore, FilesystemCas
from curioshelf.assets.measure import ImageMeasureService
from curioshelf.gen.produce import ProduceGraphService
from curioshelf.project_kinds import ProjectKinds

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


@dataclass(frozen=True)
class AssetBinding:
    """Where acquired bytes attach in the project graph."""

    entity_id: str
    state: str
    kind: str | None = None
    run_id: str | None = None
    role: str = "tip"  # tip | challenger | candidate | intermediate
    recipe: str | None = None
    tool: str | None = None
    version: str | None = None
    seed: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class CommitResult:
    ok: bool
    sha256: str | None = None
    entity_id: str | None = None
    state: str | None = None
    role: str | None = None
    measurement: dict[str, Any] | None = None
    produce: dict[str, Any] | None = None
    binding: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    intermediate: bool = False

    def as_dict(self) -> dict[str, Any]:
        out = {
            "ok": self.ok,
            "sha256": self.sha256,
            "entity_id": self.entity_id,
            "state": self.state,
            "role": self.role,
            "measurement": self.measurement,
            "produce": self.produce,
            "binding": self.binding,
            "intermediate": self.intermediate,
        }
        if self.error:
            out["error"] = self.error
        return out


class ArtifactCommitService(Protocol):
    def commit_artifact(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        data: bytes,
        provenance: dict[str, Any] | None = None,
        inputs: list[dict[str, Any]] | None = None,
        suffix: str = ".bin",
        measure: bool = True,
        frames: int | None = None,
    ) -> dict[str, Any]: ...


class DefaultArtifactCommitService:
    """CAS.put → optional measure → cell slot + produce/depends_on."""

    def __init__(
        self,
        measure: ImageMeasureService | None = None,
        produce: ProduceGraphService | None = None,
    ) -> None:
        self.measure = measure
        self.produce = produce

    def commit_artifact(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        data: bytes,
        provenance: dict[str, Any] | None = None,
        inputs: list[dict[str, Any]] | None = None,
        suffix: str = ".bin",
        measure: bool = True,
        frames: int | None = None,
    ) -> dict[str, Any]:
        ent = kinds.entities.get(binding.entity_id)
        if ent is None:
            return CommitResult(
                ok=False,
                error=f"unknown entity {binding.entity_id}",
                binding=binding.as_dict(),
            ).as_dict()

        bound_cas = cas.bind(project_root) if isinstance(cas, FilesystemCas) else cas
        meta = {
            "entity_id": binding.entity_id,
            "state": binding.state,
            "kind": binding.kind or ent.kind,
            "role": binding.role,
            "run_id": binding.run_id,
            "recipe": binding.recipe,
            "provenance": dict(provenance or {}),
        }
        digest = bound_cas.put(data, meta={k: v for k, v in meta.items() if v is not None})

        measurement = None
        if measure and self.measure is not None and suffix.lower() in IMAGE_SUFFIXES:
            measurement = self._measure_bytes(data, suffix=suffix, frames=frames)

        role = (binding.role or "tip").lower()
        intermediate = role in {"candidate", "intermediate"}
        slot = dict(ent.states.get(binding.state) or {})

        if intermediate:
            artifacts = list(slot.get("artifacts") or [])
            row = {
                "sha256": digest,
                "role": role,
                "run_id": binding.run_id,
                "seed": binding.seed,
                "recipe": binding.recipe,
                "measurement": measurement,
                "provenance": dict(provenance or {}),
            }
            artifacts.append(row)
            slot["artifacts"] = artifacts
            ent.states[binding.state] = slot
            return CommitResult(
                ok=True,
                sha256=digest,
                entity_id=binding.entity_id,
                state=binding.state,
                role=role,
                measurement=measurement,
                binding=binding.as_dict(),
                intermediate=True,
            ).as_dict()

        # Bound asset path: tip / challenger / explicit role key.
        payload = {
            "sha256": digest,
            "measurement": measurement,
            "provenance": dict(provenance or {}),
            "run_id": binding.run_id,
            "recipe": binding.recipe or (ent.metadata or {}).get("recipe"),
            "seed": binding.seed,
            "tool": binding.tool,
            "version": binding.version,
        }
        if role == "challenger":
            slot["challenger"] = {k: v for k, v in payload.items() if v is not None}
        elif role == "tip":
            tip = {k: v for k, v in payload.items() if v is not None}
            slot["tip"] = tip
            slot["sha256"] = digest
            if measurement is not None:
                slot["measurement"] = measurement
            if binding.run_id:
                slot["run_id"] = binding.run_id
        else:
            # Custom named role still lands on the slot (e.g. strip tip via role=tip).
            slot[role] = {k: v for k, v in payload.items() if v is not None}
            if role in {"still", "strip", "vector", "stem"} or role == binding.state:
                slot["sha256"] = digest
                if measurement is not None:
                    slot["measurement"] = measurement

        produce_record = None
        if self.produce is not None and role in {"tip", "challenger", binding.state}:
            produce_out = self.produce.record_produce(
                kinds,
                entity_id=binding.entity_id,
                state=binding.state,
                recipe=binding.recipe or (ent.metadata or {}).get("recipe"),
                seed=binding.seed,
                tool=binding.tool or str((provenance or {}).get("source") or "commit"),
                version=binding.version,
                inputs=inputs,
            )
            if produce_out.get("ok"):
                produce_record = produce_out.get("produce")
                # record_produce rewrote the slot — merge sha/measurement back.
                slot = dict(ent.states.get(binding.state) or {})
                slot["sha256"] = digest
                if measurement is not None:
                    slot["measurement"] = measurement
                if role == "tip":
                    tip = dict(slot.get("tip") or {})
                    tip.update({k: v for k, v in payload.items() if v is not None})
                    slot["tip"] = tip
                elif role == "challenger":
                    challenger = dict(slot.get("challenger") or {})
                    challenger.update(
                        {k: v for k, v in payload.items() if v is not None}
                    )
                    slot["challenger"] = challenger
                if binding.run_id:
                    slot["run_id"] = binding.run_id

        ent.states[binding.state] = slot
        return CommitResult(
            ok=True,
            sha256=digest,
            entity_id=binding.entity_id,
            state=binding.state,
            role=role,
            measurement=measurement,
            produce=produce_record,
            binding=binding.as_dict(),
            intermediate=False,
        ).as_dict()

    def _measure_bytes(
        self, data: bytes, *, suffix: str, frames: int | None = None
    ) -> dict[str, Any] | None:
        assert self.measure is not None
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(data)
            path = Path(tmp.name)
        try:
            return self.measure.measure(path, frames=frames)
        finally:
            path.unlink(missing_ok=True)


def synthesize_mock_png(*, seed: int, size: tuple[int, int] = (64, 64)) -> bytes:
    """Deterministic mock raster for gen backends that do not return real bytes."""
    from PIL import Image

    w, h = size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = img.load()
    assert px is not None
    r = (37 + seed * 17) % 256
    g = (91 + seed * 41) % 256
    b = (163 + seed * 7) % 256
    margin = 8 + (seed % 5)
    for y in range(margin, h - margin):
        for x in range(margin, w - margin):
            px[x, y] = (r, g, b, 255)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def join_image_hstrip(blobs: list[bytes]) -> bytes:
    """Horizontal strip join — match-3 animation strip assembly."""
    from PIL import Image

    frames = [Image.open(io.BytesIO(b)).convert("RGBA") for b in blobs]
    if not frames:
        raise ValueError("join requires at least one image")
    h = max(im.height for im in frames)
    w = sum(im.width for im in frames)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    x = 0
    for im in frames:
        out.paste(im, (x, 0), im)
        x += im.width
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()


def join_bytes_concat(blobs: list[bytes]) -> bytes:
    """Opaque byte concat — voice takes → dialog clip before a real audio muxer."""
    if not blobs:
        raise ValueError("join requires at least one blob")
    return b"".join(blobs)


def binding_from_params(
    *,
    entity_id: str,
    state: str,
    kind: str | None = None,
    run_id: str | None = None,
    role: str = "tip",
    recipe: str | None = None,
    tool: str | None = None,
    version: str | None = None,
    seed: int | None = None,
) -> AssetBinding:
    return AssetBinding(
        entity_id=entity_id,
        state=state,
        kind=kind,
        run_id=run_id,
        role=role,
        recipe=recipe,
        tool=tool,
        version=version,
        seed=seed,
    )
