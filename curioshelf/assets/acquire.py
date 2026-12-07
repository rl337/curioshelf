"""Acquire adapters — upload, txt2img, img2img, join, attach → commit_artifact.

Hosts call these with an ``AssetBinding``. Bytes arrive differently; association
is always the same commit path.

Raster acquire verbs (deliberately separate):
- ``ingest_bytes`` — third-party / handmade upload
- ``produce_cell`` — text-to-image (optional N takes)
- ``img2img`` — redraw from an existing raster source (digest/path/cell tip)
- ``join_artifacts`` / ``attach_digest`` — compose or re-bind

Meshes / materials / compounds live in ``curioshelf.scene3d`` (render_preview).
SVG and pose-measure stay out of this module.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from curioshelf.assets.binding import (
    ArtifactCommitService,
    AssetBinding,
    DefaultArtifactCommitService,
    binding_from_params,
    join_bytes_concat,
    join_image_hstrip,
    synthesize_mock_png,
)
from curioshelf.assets.cas import ContentAddressedStore, FilesystemCas
from curioshelf.gen.service import GenService
from curioshelf.project_kinds import ProjectKinds


class AcquireService(Protocol):
    def ingest_bytes(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        path: str | Path | None = None,
        data: bytes | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def produce_cell(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        template_id: str | None = None,
        n: int = 1,
        seeds: list[int] | None = None,
        backend: str = "mock",
        params: dict[str, Any] | None = None,
        bind_each: bool = False,
    ) -> dict[str, Any]: ...

    def img2img(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        source_digest: str | None = None,
        source_path: str | Path | None = None,
        source_entity_id: str | None = None,
        source_state: str | None = None,
        template_id: str | None = None,
        denoise: float | None = None,
        prompt: str | None = None,
        n: int = 1,
        seeds: list[int] | None = None,
        backend: str = "mock",
        params: dict[str, Any] | None = None,
        bind_each: bool = False,
    ) -> dict[str, Any]: ...

    def join_artifacts(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        digests: list[str] | None = None,
        op: str = "hstrip",
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def attach_digest(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        digest: str,
        provenance: dict[str, Any] | None = None,
        inputs: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]: ...


class DefaultAcquireService:
    def __init__(
        self,
        commit: ArtifactCommitService | None = None,
        gen: GenService | None = None,
    ) -> None:
        self.commit = commit or DefaultArtifactCommitService()
        self.gen = gen

    def ingest_bytes(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        path: str | Path | None = None,
        data: bytes | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        suffix = ".bin"
        if path is not None:
            p = Path(path)
            if not p.is_file():
                return {"ok": False, "error": f"missing file {p}"}
            data = p.read_bytes()
            suffix = p.suffix or ".bin"
            source_path = str(p)
        elif data is not None:
            source_path = None
        else:
            return {"ok": False, "error": "path or data required"}

        prov = {
            "source": "upload",
            "path": source_path,
            **dict(provenance or {}),
        }
        out = self.commit.commit_artifact(
            kinds,
            cas,
            project_root=project_root,
            binding=binding,
            data=data,
            provenance=prov,
            suffix=suffix,
        )
        out["acquire"] = "ingest_bytes"
        return out

    def produce_cell(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        template_id: str | None = None,
        n: int = 1,
        seeds: list[int] | None = None,
        backend: str = "mock",
        params: dict[str, Any] | None = None,
        bind_each: bool = False,
    ) -> dict[str, Any]:
        """Text-to-image acquire (no source raster). Use ``img2img`` to redraw."""
        merged = {"mode": "txt2img", **dict(params or {})}
        if merged.get("mode") == "img2img" or merged.get("source") or merged.get(
            "source_image"
        ):
            return {
                "ok": False,
                "error": "produce_cell is txt2img only; use img2img for source rasters",
            }
        return self._generate_raster(
            kinds,
            cas,
            project_root=project_root,
            binding=binding,
            template_id=template_id,
            n=n,
            seeds=seeds,
            backend=backend,
            params=merged,
            bind_each=bind_each,
            acquire="produce_cell",
            tool="gen.comfy.txt2img",
            inputs=None,
            source_digest=None,
        )

    def img2img(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        source_digest: str | None = None,
        source_path: str | Path | None = None,
        source_entity_id: str | None = None,
        source_state: str | None = None,
        template_id: str | None = None,
        denoise: float | None = None,
        prompt: str | None = None,
        n: int = 1,
        seeds: list[int] | None = None,
        backend: str = "mock",
        params: dict[str, Any] | None = None,
        bind_each: bool = False,
    ) -> dict[str, Any]:
        """Image-to-image acquire: redraw an existing raster into a bound cell.

        Source (one required): ``source_digest``, ``source_path``, or
        ``source_entity_id`` (+ optional ``source_state``, default same state /
        ``still``) reading that cell's tip sha256.
        """
        resolved = self._resolve_source_raster(
            kinds,
            cas,
            project_root=project_root,
            source_digest=source_digest,
            source_path=source_path,
            source_entity_id=source_entity_id,
            source_state=source_state,
            fallback_entity_id=binding.entity_id,
            fallback_state=binding.state,
        )
        if not resolved.get("ok"):
            return resolved
        src_digest = str(resolved["digest"])
        # Comfy LoadImage name — live backend will upload; mock uses digest as handle.
        source_image = str(resolved.get("upload_name") or src_digest)

        merged: dict[str, Any] = {
            "mode": "img2img",
            "source_image": source_image,
            **dict(params or {}),
        }
        if denoise is not None:
            merged["denoise"] = float(denoise)
        if prompt is not None:
            merged["prompt"] = prompt

        inputs = [
            {
                "entity_id": resolved.get("entity_id") or binding.entity_id,
                "state": resolved.get("state") or binding.state,
                "artifact_id": src_digest,
            }
        ]
        out = self._generate_raster(
            kinds,
            cas,
            project_root=project_root,
            binding=binding,
            template_id=template_id,
            n=n,
            seeds=seeds,
            backend=backend,
            params=merged,
            bind_each=bind_each,
            acquire="img2img",
            tool="gen.comfy.img2img",
            inputs=inputs,
            source_digest=src_digest,
        )
        if out.get("ok"):
            out["source_digest"] = src_digest
            out["denoise"] = merged.get("denoise")
            out["mode"] = "img2img"
        return out

    def _generate_raster(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        template_id: str | None,
        n: int,
        seeds: list[int] | None,
        backend: str,
        params: dict[str, Any],
        bind_each: bool,
        acquire: str,
        tool: str,
        inputs: list[dict[str, Any]] | None,
        source_digest: str | None,
    ) -> dict[str, Any]:
        if self.gen is None:
            return {"ok": False, "error": "GenService not configured"}
        if hasattr(self.gen, "kinds"):
            self.gen.kinds = kinds
        ent = kinds.entities.get(binding.entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {binding.entity_id}"}

        tmpl = (
            template_id
            or (ent.metadata or {}).get("gen_template")
            or (ent.metadata or {}).get("img2img_template")
        )
        if not tmpl:
            return {"ok": False, "error": "template_id required"}

        if seeds is None:
            seeds = list(range(int(n)))
        elif n and len(seeds) < n:
            seeds = list(seeds) + list(range(len(seeds), n))
        seeds = list(seeds)[: max(int(n), len(seeds))]

        default_role = binding.role
        if len(seeds) > 1 and not bind_each and default_role == "tip":
            default_role = "intermediate"

        artifacts: list[dict[str, Any]] = []
        for seed in seeds:
            submit = self.gen.comfy_submit(
                template_id=str(tmpl),
                params={
                    **params,
                    "seed": int(seed),
                    "entity_id": binding.entity_id,
                    "state": binding.state,
                    "run_id": binding.run_id,
                },
                backend=backend,
            )
            if not submit.get("ok"):
                return {
                    "ok": False,
                    "error": submit.get("error") or "comfy_submit failed",
                    "submit": submit,
                    "artifacts": artifacts,
                }
            art = dict(submit.get("artifact") or {})
            # Mock: distinct bytes per seed (live backends return real decoded PNGs).
            png = synthesize_mock_png(seed=int(seed) + (17 if acquire == "img2img" else 0))
            cell_binding = AssetBinding(
                entity_id=binding.entity_id,
                state=binding.state,
                kind=binding.kind or ent.kind,
                run_id=binding.run_id,
                role=default_role if not bind_each else binding.role,
                recipe=binding.recipe or (ent.metadata or {}).get("recipe"),
                tool=binding.tool or tool,
                version=binding.version or str(submit.get("template_version") or "1"),
                seed=int(seed),
            )
            prov: dict[str, Any] = {
                "source": acquire,
                "backend": backend,
                "template_id": tmpl,
                "mode": params.get("mode"),
                "profile": submit.get("profile") or art.get("profile"),
                "model_filename": submit.get("model_filename")
                or art.get("model_filename"),
                "bytes_sha256_declared": art.get("bytes_sha256"),
            }
            if source_digest:
                prov["source_digest"] = source_digest
            if params.get("denoise") is not None:
                prov["denoise"] = params["denoise"]
            committed = self.commit.commit_artifact(
                kinds,
                cas,
                project_root=project_root,
                binding=cell_binding,
                data=png,
                provenance=prov,
                inputs=inputs,
                suffix=".png",
            )
            if not committed.get("ok"):
                return committed
            artifacts.append(
                {
                    "sha256": committed.get("sha256"),
                    "seed": int(seed),
                    "role": cell_binding.role,
                    "candidate_id": art.get("candidate_id"),
                    "model_filename": submit.get("model_filename"),
                    "profile": submit.get("profile"),
                    "measurement": committed.get("measurement"),
                    "graph_mode": (submit.get("raster") or {}).get("mode")
                    or art.get("mode"),
                }
            )

        tip = None
        if len(artifacts) == 1 and artifacts[0].get("role") == "tip":
            tip = artifacts[0].get("sha256")

        return {
            "ok": True,
            "acquire": acquire,
            "entity_id": binding.entity_id,
            "state": binding.state,
            "template_id": tmpl,
            "count": len(artifacts),
            "artifacts": artifacts,
            "digests": [a["sha256"] for a in artifacts],
            "tip_sha256": tip,
            "sha256": tip or (artifacts[-1]["sha256"] if artifacts else None),
            "run_id": binding.run_id,
            "binding": binding.as_dict(),
        }

    def _resolve_source_raster(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        source_digest: str | None,
        source_path: str | Path | None,
        source_entity_id: str | None,
        source_state: str | None,
        fallback_entity_id: str,
        fallback_state: str,
    ) -> dict[str, Any]:
        bound_cas = cas.bind(project_root) if isinstance(cas, FilesystemCas) else cas
        if source_digest:
            if not bound_cas.has(source_digest):
                return {"ok": False, "error": f"missing CAS digest {source_digest}"}
            return {
                "ok": True,
                "digest": source_digest,
                "upload_name": source_digest,
                "entity_id": source_entity_id,
                "state": source_state,
            }
        if source_path is not None:
            p = Path(source_path)
            if not p.is_file():
                return {"ok": False, "error": f"missing source file {p}"}
            raw = p.read_bytes()
            digest = bound_cas.put(
                raw,
                meta={"path": str(p), "role": "img2img_source"},
            )
            return {
                "ok": True,
                "digest": digest,
                "upload_name": p.name,
                "entity_id": source_entity_id,
                "state": source_state,
            }
        eid = source_entity_id or fallback_entity_id
        st = source_state or fallback_state or "still"
        ent = kinds.entities.get(eid)
        if ent is None:
            return {"ok": False, "error": f"unknown source entity {eid}"}
        slot = ent.states.get(st) or {}
        digest = None
        if isinstance(slot, dict):
            tip = slot.get("tip") if isinstance(slot.get("tip"), dict) else None
            digest = (tip or {}).get("sha256") or slot.get("sha256")
        if not digest:
            return {
                "ok": False,
                "error": f"no tip raster on {eid}.{st}; pass source_digest or source_path",
            }
        if not bound_cas.has(str(digest)):
            return {"ok": False, "error": f"missing CAS digest {digest}"}
        return {
            "ok": True,
            "digest": str(digest),
            "upload_name": str(digest),
            "entity_id": eid,
            "state": st,
        }

    def join_artifacts(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        digests: list[str] | None = None,
        op: str = "hstrip",
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # When digests omitted, join intermediates already acquired on this cell.
        resolved = list(digests or [])
        if not resolved:
            ent = kinds.entities.get(binding.entity_id)
            if ent is None:
                return {"ok": False, "error": f"unknown entity {binding.entity_id}"}
            slot = ent.states.get(binding.state) or {}
            arts = slot.get("artifacts") if isinstance(slot, dict) else None
            if not arts:
                return {
                    "ok": False,
                    "error": "digests required (or prior intermediate artifacts on cell)",
                }
            resolved = [str(a["sha256"]) for a in arts if a.get("sha256")]
        if not resolved:
            return {"ok": False, "error": "digests required"}
        bound_cas = cas.bind(project_root) if isinstance(cas, FilesystemCas) else cas
        blobs: list[bytes] = []
        for digest in resolved:
            blob = bound_cas.get(digest)
            if blob is None:
                return {"ok": False, "error": f"missing CAS digest {digest}"}
            blobs.append(blob)

        op_l = (op or "hstrip").lower()
        if op_l in {"hstrip", "strip", "image_hstrip"}:
            joined = join_image_hstrip(blobs)
            suffix = ".png"
        elif op_l in {"concat", "bytes", "audio_concat"}:
            joined = join_bytes_concat(blobs)
            suffix = ".bin"
        else:
            return {"ok": False, "error": f"unknown join op {op!r}"}

        inputs = [
            {
                "entity_id": binding.entity_id,
                "state": binding.state,
                "artifact_id": d,
            }
            for d in resolved
        ]
        cell_binding = AssetBinding(
            entity_id=binding.entity_id,
            state=binding.state,
            kind=binding.kind,
            run_id=binding.run_id,
            role=binding.role or "tip",
            recipe=binding.recipe,
            tool=binding.tool or f"join.{op_l}",
            version=binding.version,
            seed=binding.seed,
        )
        out = self.commit.commit_artifact(
            kinds,
            cas,
            project_root=project_root,
            binding=cell_binding,
            data=joined,
            provenance={
                "source": "join",
                "op": op_l,
                "inputs": list(resolved),
                **dict(provenance or {}),
            },
            inputs=inputs,
            suffix=suffix,
            measure=suffix == ".png",
            frames=len(resolved) if op_l in {"hstrip", "strip", "image_hstrip"} else None,
        )
        out["acquire"] = "join_artifacts"
        out["op"] = op_l
        out["input_digests"] = list(resolved)
        out["input_count"] = len(resolved)
        return out

    def attach_digest(
        self,
        kinds: ProjectKinds,
        cas: ContentAddressedStore,
        *,
        project_root: Path,
        binding: AssetBinding,
        digest: str,
        provenance: dict[str, Any] | None = None,
        inputs: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        bound_cas = cas.bind(project_root) if isinstance(cas, FilesystemCas) else cas
        blob = bound_cas.get(digest)
        if blob is None:
            return {"ok": False, "error": f"missing CAS digest {digest}"}
        # Re-commit same bytes (idempotent CAS) under the new binding.
        meta = bound_cas.meta(digest) or {}
        suffix = ".png" if (meta.get("path") or "").endswith(".png") else ".bin"
        # Prefer png measure when bytes look like PNG.
        if blob[:8] == b"\x89PNG\r\n\x1a\n":
            suffix = ".png"
        out = self.commit.commit_artifact(
            kinds,
            cas,
            project_root=project_root,
            binding=binding,
            data=blob,
            provenance={
                "source": "cas",
                "prior_digest": digest,
                **dict(provenance or {}),
            },
            inputs=inputs,
            suffix=suffix,
        )
        out["acquire"] = "attach_digest"
        return out


def parse_binding(**params: Any) -> AssetBinding:
    return binding_from_params(
        entity_id=str(params["entity_id"]),
        state=str(params.get("state") or "still"),
        kind=params.get("kind"),
        run_id=params.get("run_id"),
        role=str(params.get("role") or "tip"),
        recipe=params.get("recipe"),
        tool=params.get("tool"),
        version=params.get("version"),
        seed=params.get("seed"),
    )
