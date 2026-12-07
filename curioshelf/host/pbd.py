"""Pale Blue Dot host helpers over ``HeadlessClient``.

PBD tools should acquire bytes (upload / produce / join) and always pass a
binding (entity, state, run, role). This module is convenience only — Studio
verbs remain the source of truth.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from curioshelf.host.client import HeadlessClient


class PaleBlueDotClient(HeadlessClient):
    """Headless client with PBD-shaped acquire/bind helpers."""

    def upload_cell(
        self,
        *,
        entity_id: str,
        state: str,
        path: str | Path,
        run_id: str | None = None,
        role: str = "tip",
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Third-party / handmade bytes → bound cell tip (or role)."""
        return self.ingest_bytes(
            entity_id=entity_id,
            state=state,
            path=str(path),
            role=role,
            run_id=run_id,
            provenance=provenance or {"host": "palebluedot"},
        )

    def generate_takes(
        self,
        *,
        entity_id: str,
        state: str,
        n: int = 5,
        seeds: list[int] | None = None,
        template_id: str | None = None,
        run_id: str | None = None,
        backend: str = "mock",
    ) -> dict[str, Any]:
        """Text-to-image N takes as intermediates (dialog lines, strip frames, …)."""
        return self.produce_cell(
            entity_id=entity_id,
            state=state,
            template_id=template_id,
            n=n,
            seeds=seeds,
            run_id=run_id,
            backend=backend,
            role="tip",  # multi-take demotes to intermediate inside acquire
        )

    def redraw_from_source(
        self,
        *,
        entity_id: str,
        state: str,
        source_path: str | Path | None = None,
        source_digest: str | None = None,
        source_entity_id: str | None = None,
        source_state: str | None = None,
        template_id: str | None = None,
        denoise: float = 0.45,
        prompt: str | None = None,
        seed: int | None = None,
        run_id: str | None = None,
        backend: str = "mock",
    ) -> dict[str, Any]:
        """PBD faces-style img2img: source raster → redrawn tip (depends_on source)."""
        params: dict[str, Any] = {
            "entity_id": entity_id,
            "state": state,
            "template_id": template_id,
            "denoise": denoise,
            "prompt": prompt,
            "run_id": run_id,
            "backend": backend,
            "role": "tip",
            "source_path": str(source_path) if source_path is not None else None,
            "source_digest": source_digest,
            "source_entity_id": source_entity_id,
            "source_state": source_state,
        }
        if seed is not None:
            params["seeds"] = [int(seed)]
            params["n"] = 1
        return self.img2img(**{k: v for k, v in params.items() if v is not None})

    def join_takes_as_tip(
        self,
        *,
        entity_id: str,
        state: str,
        op: str = "hstrip",
        run_id: str | None = None,
        digests: list[str] | None = None,
    ) -> dict[str, Any]:
        """Join prior intermediates (or explicit digests) and bind as tip."""
        params: dict[str, Any] = {
            "entity_id": entity_id,
            "state": state,
            "op": op,
            "role": "tip",
            "run_id": run_id,
        }
        if digests is not None:
            params["digests"] = digests
        return self.join_artifacts(**params)

    def produce_joined_cell(
        self,
        *,
        entity_id: str,
        state: str,
        n: int = 5,
        seeds: list[int] | None = None,
        template_id: str | None = None,
        run_id: str | None = None,
        op: str = "hstrip",
        backend: str = "mock",
    ) -> dict[str, Any]:
        """produce×N intermediates then join → tip (voice takes → clip, frames → strip)."""
        produced = self.generate_takes(
            entity_id=entity_id,
            state=state,
            n=n,
            seeds=seeds,
            template_id=template_id,
            run_id=run_id,
            backend=backend,
        )
        if not produced.get("ok"):
            return produced
        pdata = produced.get("data") or produced
        joined = self.join_takes_as_tip(
            entity_id=entity_id,
            state=state,
            op=op,
            run_id=run_id,
            digests=pdata.get("digests"),
        )
        jdata = joined.get("data") or joined
        return {
            "ok": bool(joined.get("ok")),
            "produced": produced,
            "joined": joined,
            "tip_sha256": jdata.get("sha256"),
            "input_count": jdata.get("input_count") or pdata.get("count"),
        }
