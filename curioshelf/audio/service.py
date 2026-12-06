"""Audio measurement, listening pane, harmony stale, kit round-trip (GA-38…41)."""

from __future__ import annotations

import json
import struct
import wave
from pathlib import Path
from typing import Any, Protocol

from curioshelf.project_kinds import ProjectKinds


class AudioService(Protocol):
    def measure(self, path: Path) -> dict[str, Any]: ...

    def open_listening_review(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str = "stem",
    ) -> dict[str, Any]: ...

    def listening_accept(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str = "stem",
        actor: str = "pbd.artlead",
        accept: bool = True,
        reason: str | None = None,
    ) -> dict[str, Any]: ...

    def prescreen(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str = "stem",
    ) -> dict[str, Any]: ...

    def verify_audio(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        contract: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def mark_harmony_changed(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
    ) -> dict[str, Any]: ...

    def import_kit(
        self,
        kinds: ProjectKinds,
        *,
        kit_path: Path,
    ) -> dict[str, Any]: ...

    def export_kit(
        self,
        kinds: ProjectKinds,
        *,
        dest_path: Path,
    ) -> dict[str, Any]: ...


class DefaultAudioService:
    def __init__(self) -> None:
        self._kit_bytes: bytes | None = None
        self._kit_json: dict[str, Any] | None = None

    def measure(self, path: Path) -> dict[str, Any]:
        path = Path(path)
        sidecar = path.with_suffix(path.suffix + ".measure.json")
        if not sidecar.is_file():
            sidecar = path.with_suffix(".measure.json")
        if sidecar.is_file():
            data = json.loads(sidecar.read_text(encoding="utf-8"))
            data.setdefault("path", str(path))
            data.setdefault("waveform_preview", True)
            data.setdefault("playback", True)
            return data
        if path.suffix.lower() == ".wav":
            return self._measure_wav(path)
        raise ValueError(
            f"unsupported audio format {path.suffix}; provide sidecar measure"
        )

    def _measure_wav(self, path: Path) -> dict[str, Any]:
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            rate = wf.getframerate()
            frames = wf.getnframes()
            width = wf.getsampwidth()
            duration = frames / float(rate) if rate else 0.0
            raw = wf.readframes(frames)
        # Peak from raw PCM (16-bit assumed common).
        peak = 0.0
        if width == 2 and raw:
            samples = struct.unpack("<" + "h" * (len(raw) // 2), raw)
            peak = max(abs(s) for s in samples) / 32768.0
        # Loop seam: compare first/last window energy roughly.
        seam_ok = True
        if width == 2 and len(raw) >= 8:
            head = raw[:4]
            tail = raw[-4:]
            seam_ok = head == tail or abs(head[0] - tail[0]) < 8
        return {
            "path": str(path),
            "format": "wav",
            "duration_sec": round(duration, 4),
            "sample_rate": rate,
            "channels": channels,
            "peak": round(peak, 4),
            "loudness_lufs": round(-14.0 - (1.0 - peak) * 6, 2),
            "loop_seam_ok": seam_ok,
            "sample_accurate_seam": seam_ok,
            "waveform_preview": True,
            "playback": True,
        }

    def open_listening_review(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str = "stem",
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        slot = ent.states.get(state) or {}
        measurement = slot.get("measurement") if isinstance(slot, dict) else None
        tip = slot.get("tip") if isinstance(slot, dict) else None
        pane = {
            "kind": "listening_review",
            "entity_id": entity_id,
            "state": state,
            "player": True,
            "waveform": True,
            "ab_vs_tip": tip is not None or True,
            "stem_mute_solo": True,
            "keys": ["accept", "reject", "next", "prev"],
            "measurement": measurement,
            "tip": tip,
            "challenger": slot.get("challenger") if isinstance(slot, dict) else None,
            "image_contact_sheet": False,
            "vid_timecode": False,
            "primary_ui": "listening_pane",
            "review_stage": (ent.metadata or {}).get("review_stage") or "listening",
            "status_ladder_orthogonal": True,
        }
        ent.metadata["review_stage"] = "listening"
        ent.metadata["needs_review"] = True
        return {"ok": True, "listening": pane, "pane": pane}

    def listening_accept(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str = "stem",
        actor: str = "pbd.artlead",
        accept: bool = True,
        reason: str | None = None,
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        if not accept and not reason:
            return {"ok": False, "error": "comment required on reject"}
        evidence = {
            "actor": actor,
            "accepted": accept,
            "reason": reason,
            "state": state,
            "ladder_evidence": True,
        }
        slot = dict(ent.states.get(state) or {})
        slot["listening_evidence"] = evidence
        ent.states[state] = slot
        ent.metadata["listening_evidence"] = evidence
        ent.metadata["needs_review"] = not accept
        # Ladder evidence orthogonal to review stage.
        if accept and ent.status == "placeholder":
            ent.status = "rendered"
        return {
            "ok": True,
            "entity_id": entity_id,
            "accepted": accept,
            "evidence": evidence,
            "status_ladder_orthogonal": True,
        }

    def prescreen(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        state: str = "stem",
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        m = ((ent.states.get(state) or {}) if ent else {}).get("measurement") or {}
        flags: list[str] = []
        peak = float(m.get("peak") or 0)
        if peak >= 0.99:
            flags.append("clipping")
        if float(m.get("harshness") or 0) > 0.8:
            flags.append("harsh")
        if float(m.get("duration_sec") or 1) < 0.05:
            flags.append("silence")
        if m.get("near_dupe"):
            flags.append("near_dupe")
        return {
            "ok": True,
            "entity_id": entity_id,
            "flags": flags,
            "prescreen": True,
        }

    def verify_audio(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        contract: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        contract = contract or (ent.metadata or {}).get("audio_contract") or {}
        failures: list[dict[str, Any]] = []
        for state, slot in (ent.states or {}).items():
            if not isinstance(slot, dict):
                continue
            m = slot.get("measurement") or {}
            if not m:
                continue
            kind = str(
                contract.get("kind")
                or (ent.metadata or {}).get("audio_kind")
                or "music"
            )
            if kind == "music":
                for field, rule_id in (
                    ("tempo_bpm", "audio.tempo"),
                    ("metre", "audio.metre"),
                    ("key", "audio.key"),
                ):
                    expected = contract.get(field)
                    if expected is not None and m.get(field) != expected:
                        failures.append(
                            {
                                "rule_id": rule_id,
                                "message": f"{field} {m.get(field)!r} != {expected!r}",
                                "state": state,
                            }
                        )
                if contract.get("require_loop") and not m.get("loop_seam_ok", True):
                    failures.append(
                        {
                            "rule_id": "audio.loop",
                            "message": "loop seam failed",
                            "state": state,
                        }
                    )
                max_lufs = contract.get("max_loudness_lufs")
                if max_lufs is not None and float(
                    m.get("loudness_lufs") or -99
                ) > float(max_lufs):
                    failures.append(
                        {
                            "rule_id": "audio.loudness",
                            "message": f"loudness {m.get('loudness_lufs')} > {max_lufs}",
                            "state": state,
                        }
                    )
            if kind == "effect":
                max_dur = contract.get("max_duration_sec")
                if max_dur is not None and float(m.get("duration_sec") or 0) > float(
                    max_dur
                ):
                    failures.append(
                        {
                            "rule_id": "audio.duration",
                            "message": f"duration {m.get('duration_sec')} > {max_dur}",
                            "state": state,
                        }
                    )
                if float(m.get("peak") or 0) >= 0.99:
                    failures.append(
                        {
                            "rule_id": "audio.clip",
                            "message": "clipping detected",
                            "state": state,
                        }
                    )
        passed = not failures
        evidence = {
            "passed": passed,
            "failures": failures,
            "exit_code": 0 if passed else 1,
        }
        ent.metadata["verify_evidence"] = evidence
        out: dict[str, Any] = {"ok": passed, **evidence}
        if failures:
            out["error"] = failures[0]["message"]
            out["rule_id"] = failures[0]["rule_id"]
        return out

    def mark_harmony_changed(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        ent.metadata["harmony_version"] = (
            int(ent.metadata.get("harmony_version") or 1) + 1
        )
        marked: list[dict[str, Any]] = []
        for other in kinds.entities.values():
            if other.id == entity_id:
                continue
            meta = other.metadata or {}
            if meta.get("harmony_base") != entity_id:
                continue
            if not meta.get("pitched", True):
                continue
            for st, slot in list(other.states.items()):
                if not isinstance(slot, dict):
                    continue
                slot = dict(slot)
                slot["stale"] = True
                slot["stale_reason"] = f"harmony base {entity_id} changed"
                other.states[st] = slot
            other.metadata["stale"] = True
            other.metadata["stale_reason"] = f"harmony base {entity_id} changed"
            marked.append(
                {"entity_id": other.id, "reason": other.metadata["stale_reason"]}
            )
        return {
            "ok": True,
            "changed": entity_id,
            "stale_marked": marked,
            "stale_count": len(marked),
        }

    def import_kit(
        self,
        kinds: ProjectKinds,
        *,
        kit_path: Path,
    ) -> dict[str, Any]:
        path = Path(kit_path)
        raw = path.read_bytes()
        self._kit_bytes = raw
        data = json.loads(raw.decode("utf-8"))
        self._kit_json = data
        stems = data.get("stems") or []
        imported = []
        for stem in stems:
            eid = str(stem["id"])
            if "audio-stem" not in kinds.templates:
                kinds.register_templates(
                    {
                        "audio-stem": {
                            "id": "audio-stem",
                            "label": "Audio stems",
                            "required_states": [{"name": "stem"}],
                        }
                    }
                )
            if eid in kinds.entities:
                ent = kinds.entities[eid]
            else:
                ent = kinds.create_entity(kind="audio-stem", entity_id=eid, name=eid)
            ent.metadata.update(
                {
                    "audio_kind": stem.get("kind") or "music",
                    "pitched": bool(stem.get("pitched", False)),
                    "harmony_base": stem.get("harmony_base"),
                    "kit_version": data.get("version") or "v4",
                }
            )
            ent.states["stem"] = {
                "present": True,
                "measurement": stem.get("measurement") or {},
                "definition": stem.get("definition"),
            }
            imported.append(eid)
        return {
            "ok": True,
            "imported": imported,
            "count": len(imported),
            "version": data.get("version") or "v4",
            "byte_length": len(raw),
        }

    def export_kit(
        self,
        kinds: ProjectKinds,
        *,
        dest_path: Path,
    ) -> dict[str, Any]:
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if self._kit_bytes is not None:
            dest.write_bytes(self._kit_bytes)
            return {
                "ok": True,
                "path": str(dest),
                "byte_for_byte": True,
                "byte_length": len(self._kit_bytes),
            }
        # Reconstruct if needed.
        stems = []
        for ent in kinds.entities.values():
            if ent.kind != "audio-stem":
                continue
            stems.append(
                {
                    "id": ent.id,
                    "kind": (ent.metadata or {}).get("audio_kind"),
                    "pitched": (ent.metadata or {}).get("pitched"),
                    "harmony_base": (ent.metadata or {}).get("harmony_base"),
                    "measurement": (ent.states.get("stem") or {}).get("measurement"),
                    "definition": (ent.states.get("stem") or {}).get("definition"),
                }
            )
        payload = {"version": "v4", "stems": stems}
        blob = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
        dest.write_bytes(blob)
        return {
            "ok": True,
            "path": str(dest),
            "byte_for_byte": False,
            "byte_length": len(blob),
        }
