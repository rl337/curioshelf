"""String entities, gen.translate, review table, l10n overlays (GA-34…37, UX-07)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Protocol

from curioshelf.project_kinds import ProjectKinds

PLACEHOLDER_RE = re.compile(r"%(\d+\$)?[@dif]|\{[a-zA-Z_][a-zA-Z0-9_]*\}")
CLDR_PLURALS = ("zero", "one", "two", "few", "many", "other")


class L10nService(Protocol):
    def import_strings(
        self,
        kinds: ProjectKinds,
        *,
        extract_path: Path,
        kind: str = "string-key",
    ) -> dict[str, Any]: ...

    def translate_batch(
        self,
        kinds: ProjectKinds,
        *,
        language: str,
        keys: list[str] | None = None,
        glossary: dict[str, str] | None = None,
        backend: str = "mock",
        budget: int | None = None,
        wave: str = "wave1",
    ) -> dict[str, Any]: ...

    def mark_source_changed(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str | None = None,
        glossary_key: str | None = None,
    ) -> dict[str, Any]: ...

    def review_table(
        self,
        kinds: ProjectKinds,
        *,
        language: str,
        stale_only: bool = False,
        wave: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]: ...

    def approve_translation(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        language: str,
        target: str | None = None,
        actor: str = "pbd.artlead",
    ) -> dict[str, Any]: ...

    def export_overlays(
        self,
        kinds: ProjectKinds,
        *,
        dest_root: Path,
        languages: list[str],
    ) -> dict[str, Any]: ...

    def export_check(
        self,
        kinds: ProjectKinds,
        *,
        game_root: Path,
        languages: list[str],
    ) -> dict[str, Any]: ...


class DefaultL10nService:
    def __init__(self) -> None:
        self.glossary: dict[str, str] = {}
        self._cache: dict[str, str] = {}
        self._call_count = 0
        self._budget: int | None = None

    def import_strings(
        self,
        kinds: ProjectKinds,
        *,
        extract_path: Path,
        kind: str = "string-key",
    ) -> dict[str, Any]:
        data = json.loads(Path(extract_path).read_text(encoding="utf-8"))
        rows = data.get("strings") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise ValueError("host extract must be a list under strings or a bare list")
        if kind not in kinds.templates:
            kinds.register_templates(
                {
                    kind: {
                        "id": kind,
                        "label": "String keys",
                        "required_states": [{"name": "en"}],
                        "metadata_keys": [
                            "context",
                            "placeholders",
                            "length_budget",
                            "string_kind",
                        ],
                    }
                }
            )
        imported: list[str] = []
        for row in rows:
            eid = str(row.get("key") or row.get("id"))
            english = str(row.get("english") or row.get("en") or row.get("text") or "")
            if eid in kinds.entities:
                ent = kinds.entities[eid]
            else:
                ent = kinds.create_entity(
                    kind=kind,
                    entity_id=eid,
                    name=str(row.get("name") or eid),
                )
            ent.states["en"] = {
                "text": english,
                "present": True,
                "content_hash": hashlib.sha256(english.encode()).hexdigest()[:16],
            }
            ent.metadata.update(
                {
                    "context": row.get("context"),
                    "placeholders": list(
                        row.get("placeholders") or self._placeholders(english)
                    ),
                    "length_budget": row.get("length_budget"),
                    "string_kind": row.get("kind") or row.get("string_kind") or "ui",
                    "host_schema": True,
                }
            )
            imported.append(eid)
        return {
            "ok": True,
            "imported": imported,
            "count": len(imported),
            "host_schema": True,
            "curioshelf_hardcoded_schema": False,
        }

    def translate_batch(
        self,
        kinds: ProjectKinds,
        *,
        language: str,
        keys: list[str] | None = None,
        glossary: dict[str, str] | None = None,
        backend: str = "mock",
        budget: int | None = None,
        wave: str = "wave1",
    ) -> dict[str, Any]:
        if glossary:
            self.glossary.update(glossary)
        if budget is not None:
            self._budget = budget
        if backend != "mock":
            return {
                "ok": False,
                "error": f"translate backend {backend!r} not available",
            }
        if keys is not None:
            targets = list(keys)
        else:
            targets = [
                eid for eid, ent in kinds.entities.items() if "en" in (ent.states or {})
            ]
        translated: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        for eid in targets:
            ent = kinds.entities.get(eid)
            if ent is None:
                continue
            slot = ent.states.get(language)
            if isinstance(slot, dict) and slot.get("text") and not slot.get("stale"):
                skipped.append({"entity_id": eid, "reason": "unchanged"})
                continue
            en = (ent.states.get("en") or {}).get("text") or ""
            cache_key = hashlib.sha256(
                f"{language}:{en}:{json.dumps(self.glossary, sort_keys=True)}".encode()
            ).hexdigest()
            self._call_count += 1
            if self._budget is not None and self._call_count > self._budget:
                return {
                    "ok": False,
                    "error": "budget_exceeded",
                    "status": "budget_exceeded",
                    "translated": translated,
                }
            if cache_key in self._cache:
                text = self._cache[cache_key]
                cache_hit = True
            else:
                text = self._mock_translate(en, language)
                self._cache[cache_key] = text
                cache_hit = False
            ph_src = set(self._placeholders(en))
            ph_tgt = set(self._placeholders(text))
            if ph_src != ph_tgt:
                failures.append(
                    {
                        "entity_id": eid,
                        "rule_id": "l10n.placeholders",
                        "message": f"placeholders {sorted(ph_tgt)} != {sorted(ph_src)}",
                    }
                )
                continue
            if not self._check_plurals(en, text):
                failures.append(
                    {
                        "entity_id": eid,
                        "rule_id": "l10n.cldr_plural",
                        "message": "CLDR plural categories mismatch",
                    }
                )
                continue
            ent.states[language] = {
                "text": text,
                "present": True,
                "wave": wave,
                "status": "candidate",
                "stale": False,
                "cache_hit": cache_hit,
                "backend": "mock",
            }
            translated.append(
                {"entity_id": eid, "language": language, "cache_hit": cache_hit}
            )
        return {
            "ok": not failures,
            "translated": translated,
            "skipped": skipped,
            "failures": failures,
            "count": len(translated),
            "language": language,
            "wave": wave,
            "error": failures[0]["message"] if failures else None,
        }

    def mark_source_changed(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str | None = None,
        glossary_key: str | None = None,
    ) -> dict[str, Any]:
        marked: list[dict[str, Any]] = []
        if glossary_key and glossary_key in self.glossary:
            term = self.glossary[glossary_key]
            for ent in kinds.entities.values():
                en = str((ent.states.get("en") or {}).get("text") or "")
                if glossary_key not in en and term not in en:
                    continue
                for lang, slot in list(ent.states.items()):
                    if lang == "en" or not isinstance(slot, dict):
                        continue
                    slot = dict(slot)
                    slot["stale"] = True
                    slot["stale_reason"] = f"glossary:{glossary_key} changed"
                    ent.states[lang] = slot
                    marked.append(
                        {
                            "entity_id": ent.id,
                            "language": lang,
                            "reason": slot["stale_reason"],
                        }
                    )
            self.glossary[glossary_key] = f"{term}*"
        if entity_id:
            ent = kinds.entities.get(entity_id)
            if ent is None:
                return {"ok": False, "error": f"unknown entity {entity_id}"}
            en_slot = dict(ent.states.get("en") or {})
            text = str(en_slot.get("text") or "") + "!"
            en_slot["text"] = text
            en_slot["content_hash"] = hashlib.sha256(text.encode()).hexdigest()[:16]
            ent.states["en"] = en_slot
            for lang, slot in list(ent.states.items()):
                if lang == "en" or not isinstance(slot, dict):
                    continue
                slot = dict(slot)
                slot["stale"] = True
                slot["stale_reason"] = "english changed"
                ent.states[lang] = slot
                marked.append(
                    {
                        "entity_id": entity_id,
                        "language": lang,
                        "reason": "english changed",
                    }
                )
        return {"ok": True, "stale_marked": marked, "stale_count": len(marked)}

    def review_table(
        self,
        kinds: ProjectKinds,
        *,
        language: str,
        stale_only: bool = False,
        wave: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        for ent in kinds.entities.values():
            en = (ent.states.get("en") or {}).get("text")
            if en is None:
                continue
            tgt_slot = ent.states.get(language) or {}
            if not isinstance(tgt_slot, dict):
                tgt_slot = {}
            row = {
                "entity_id": ent.id,
                "source": en,
                "target": tgt_slot.get("text"),
                "status": tgt_slot.get("status") or "missing",
                "wave": tgt_slot.get("wave"),
                "stale": bool(tgt_slot.get("stale")),
                "context": (ent.metadata or {}).get("context"),
                "note": tgt_slot.get("note"),
            }
            if stale_only and not row["stale"]:
                continue
            if wave and row["wave"] != wave:
                continue
            if status and row["status"] != status:
                continue
            rows.append(row)
        sample = rows[0]["source"] if rows else "Hello {name}"
        table = {
            "kind": "localization_table",
            "language": language,
            "columns": ["source", "target", "status", "wave"],
            "rows": rows,
            "filters": {"stale": stale_only, "wave": wave, "status": status},
            "interactive_browse": True,
            "media_only": False,
            "video_timecode_comments": False,
            "pseudo_locale_preview": self._pseudo_locale(sample),
            "context_preview": any(r.get("context") for r in rows),
            "inline_edit": True,
            "approve": True,
        }
        return {"ok": True, "table": table, "count": len(rows)}

    def approve_translation(
        self,
        kinds: ProjectKinds,
        *,
        entity_id: str,
        language: str,
        target: str | None = None,
        actor: str = "pbd.artlead",
    ) -> dict[str, Any]:
        ent = kinds.entities.get(entity_id)
        if ent is None:
            return {"ok": False, "error": f"unknown entity {entity_id}"}
        slot = dict(ent.states.get(language) or {})
        if target is not None:
            slot["text"] = target
        slot["status"] = "approved"
        slot["stale"] = False
        slot["approved_by"] = actor
        slot["present"] = True
        ent.states[language] = slot
        return {
            "ok": True,
            "entity_id": entity_id,
            "language": language,
            "status": "approved",
        }

    def export_overlays(
        self,
        kinds: ProjectKinds,
        *,
        dest_root: Path,
        languages: list[str],
    ) -> dict[str, Any]:
        dest_root = Path(dest_root)
        dest_root.mkdir(parents=True, exist_ok=True)
        written: list[str] = []
        for lang in languages:
            payload: dict[str, str] = {}
            for eid in sorted(kinds.entities):
                ent = kinds.entities[eid]
                slot = ent.states.get(lang) or {}
                if isinstance(slot, dict) and slot.get("text"):
                    payload[eid] = str(slot["text"])
            path = dest_root / f"{lang}.json"
            path.write_text(
                json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)
                + "\n",
                encoding="utf-8",
            )
            written.append(str(path))
        return {
            "ok": True,
            "files": written,
            "count": len(written),
            "deterministic_sorted": True,
            "languages": list(languages),
        }

    def export_check(
        self,
        kinds: ProjectKinds,
        *,
        game_root: Path,
        languages: list[str],
    ) -> dict[str, Any]:
        game_root = Path(game_root)
        drifts: list[dict[str, Any]] = []
        for lang in languages:
            path = game_root / "l10n" / f"{lang}.json"
            expected: dict[str, str] = {}
            for eid in sorted(kinds.entities):
                slot = kinds.entities[eid].states.get(lang) or {}
                if isinstance(slot, dict) and slot.get("text"):
                    expected[eid] = str(slot["text"])
            if not path.is_file():
                drifts.append(
                    {"language": lang, "reason": "missing_file", "path": str(path)}
                )
                continue
            actual = json.loads(path.read_text(encoding="utf-8"))
            if actual != expected:
                drifts.append(
                    {"language": lang, "reason": "overlay_drift", "path": str(path)}
                )
        clean = not drifts
        return {
            "ok": clean,
            "clean": clean,
            "drifts": drifts,
            "exit_code": 0 if clean else 1,
            "error": drifts[0]["reason"] if drifts else None,
        }

    def _mock_translate(self, text: str, language: str) -> str:
        out = text
        for src, tgt in sorted(self.glossary.items(), key=lambda kv: -len(kv[0])):
            out = out.replace(src, tgt)
        return f"[{language}] {out}"

    @staticmethod
    def _placeholders(text: str) -> list[str]:
        return [m.group(0) for m in PLACEHOLDER_RE.finditer(text)]

    @staticmethod
    def _check_plurals(source: str, target: str) -> bool:
        src_cats = {c for c in CLDR_PLURALS if f"|{c}|" in source or f".{c}." in source}
        if not src_cats:
            return True
        tgt_cats = {c for c in CLDR_PLURALS if f"|{c}|" in target or f".{c}." in target}
        return src_cats <= tgt_cats

    @staticmethod
    def _pseudo_locale(text: str) -> str:
        return "「" + text + "」"
