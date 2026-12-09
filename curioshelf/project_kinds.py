"""Project-defined entity kinds (GA-01) — alongside story kinds, not replacing them.

Kinds live in ``curioshelf.json`` under ``kinds`` (or a sidecar file referenced
from there). Templates list required state slots and optional media expectations.
A configurable status ladder is per project.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_STATUS_LADDER = (
    "placeholder",
    "intermediate",
    "rendered",
    "final",
)


@dataclass(frozen=True)
class StateSlot:
    name: str
    media: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name}
        if self.media:
            out["media"] = dict(self.media)
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any] | str) -> StateSlot:
        if isinstance(data, str):
            return cls(name=data)
        return cls(name=str(data["name"]), media=dict(data.get("media") or {}))


@dataclass(frozen=True)
class KindTemplate:
    id: str
    label: str
    required_states: tuple[StateSlot, ...]
    metadata_keys: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "required_states": [s.to_dict() for s in self.required_states],
            "metadata_keys": list(self.metadata_keys),
        }

    @classmethod
    def from_dict(cls, kind_id: str, data: dict[str, Any]) -> KindTemplate:
        raw_states = data.get("required_states") or data.get("required_views") or []
        states = tuple(StateSlot.from_dict(s) for s in raw_states)
        return cls(
            id=kind_id,
            label=str(data.get("label") or kind_id),
            required_states=states,
            metadata_keys=tuple(data.get("metadata_keys") or ()),
        )


@dataclass
class KindEntity:
    """One game-asset entity with per-state slots (cells)."""

    id: str
    kind: str
    name: str
    status: str = "placeholder"
    metadata: dict[str, Any] = field(default_factory=dict)
    # state name → present artifact/evidence (truthy when filled)
    states: dict[str, Any] = field(default_factory=dict)

    def variants(self) -> list[str]:
        """Variant names of an object that holds several looks of one thing.

        A cell named ``<variant>.<view>`` (``open.vector``) belongs to a variant; a plain ``<view>`` cell belongs to
        the object itself.  An entity with no dotted cells has no variants.
        """
        return sorted({k.split(".", 1)[0] for k, v in self.states.items() if v and "." in k})

    def missing_states(self, template: KindTemplate) -> list[str]:
        """Required states not yet filled.  With variants, every variant needs every required view."""
        variants = self.variants()
        if not variants:
            return [s.name for s in template.required_states if not self.states.get(s.name)]
        return [
            f"{v}.{s.name}"
            for v in variants
            for s in template.required_states
            if not self.states.get(f"{v}.{s.name}")
        ]

    def is_complete(self, template: KindTemplate) -> bool:
        return not self.missing_states(template)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "status": self.status,
            "metadata": dict(self.metadata),
            "states": dict(self.states),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> KindEntity:
        return cls(
            id=str(data["id"]),
            kind=str(data["kind"]),
            name=str(data.get("name") or data["id"]),
            status=str(data.get("status") or "placeholder"),
            metadata=dict(data.get("metadata") or {}),
            states=dict(data.get("states") or {}),
        )


@dataclass
class ProjectKinds:
    status_ladder: tuple[str, ...] = DEFAULT_STATUS_LADDER
    templates: dict[str, KindTemplate] = field(default_factory=dict)
    entities: dict[str, KindEntity] = field(default_factory=dict)
    # locale id -> registry entry (label, fallback, dir, plurals, selectors, source, overlay); see curioshelf/l10n/catalogue.py
    locales: dict[str, dict[str, Any]] = field(default_factory=dict)
    # (key, variant, locale) -> {text, state, source_hash, entity?, ...extras}
    strings: dict[tuple[str, str, str], dict[str, Any]] = field(default_factory=dict)

    def kind_ids(self) -> list[str]:
        return sorted(self.templates)

    def structure_items(self) -> list[dict[str, Any]]:
        """Interactive-rail entries for Studio STRUCTURE merge."""
        return [
            {
                "id": t.id,
                "label": t.label,
                "kind": t.id,
                "origin": "project_kind",
            }
            for t in sorted(self.templates.values(), key=lambda x: x.id)
        ]

    def register_templates(self, templates: dict[str, Any] | list[Any]) -> None:
        if isinstance(templates, list):
            for item in templates:
                kid = str(item["id"])
                self.templates[kid] = KindTemplate.from_dict(kid, item)
            return
        for kid, data in templates.items():
            payload = dict(data)
            payload.setdefault("id", kid)
            self.templates[str(kid)] = KindTemplate.from_dict(str(kid), payload)

    def create_entity(
        self,
        *,
        kind: str,
        entity_id: str,
        name: str | None = None,
        status: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> KindEntity:
        if kind not in self.templates:
            raise KeyError(f"unknown kind {kind!r}; declare it in project kinds first")
        ladder = self.status_ladder
        st = status or (ladder[0] if ladder else "placeholder")
        if st not in ladder:
            raise ValueError(f"status {st!r} not in ladder {list(ladder)}")
        tmpl = self.templates[kind]
        ent = KindEntity(
            id=entity_id,
            kind=kind,
            name=name or entity_id,
            status=st,
            metadata=dict(metadata or {}),
            states={s.name: None for s in tmpl.required_states},
        )
        self.entities[entity_id] = ent
        return ent

    def entity_summary(self, entity_id: str) -> dict[str, Any] | None:
        ent = self.entities.get(entity_id)
        if ent is None:
            return None
        tmpl = self.templates[ent.kind]
        missing = ent.missing_states(tmpl)
        return {
            **ent.to_dict(),
            "required_states": [s.name for s in tmpl.required_states],
            "missing_states": missing,
            "complete": not missing,
            "state_count": len(tmpl.required_states),
            "filled_state_count": sum(
                1 for s in tmpl.required_states if ent.states.get(s.name)
            ),
        }

    def to_config_dict(self) -> dict[str, Any]:
        return {
            "status_ladder": list(self.status_ladder),
            "templates": {k: v.to_dict() for k, v in self.templates.items()},
        }

    def to_store_dict(self) -> dict[str, Any]:
        return {
            **self.to_config_dict(),
            "entities": {eid: e.to_dict() for eid, e in self.entities.items()},
        }

    @classmethod
    def from_config_dict(cls, data: dict[str, Any] | None) -> ProjectKinds:
        data = data or {}
        ladder = tuple(data.get("status_ladder") or DEFAULT_STATUS_LADDER)
        pk = cls(status_ladder=ladder)
        templates = data.get("templates") or data.get("kinds") or {}
        if templates:
            pk.register_templates(templates)
        for eid, edata in (data.get("entities") or {}).items():
            pk.entities[str(eid)] = KindEntity.from_dict({**edata, "id": eid})
        return pk


def load_kinds_file(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if "kinds" in raw and isinstance(raw["kinds"], dict):
        # Allow wrapping in curioshelf.json shape
        return raw["kinds"]
    return raw


def _read_json_catalogue(project_root: Path) -> ProjectKinds:
    cfg = project_root / "curioshelf.json"
    data: dict[str, Any] = {}
    if cfg.is_file():
        data = json.loads(cfg.read_text(encoding="utf-8"))
    kinds_block = data.get("kinds")
    kinds_path = data.get("kinds_file")
    if kinds_path:
        side = (project_root / kinds_path).resolve()
        loaded = load_kinds_file(side)
        # sidecar overrides / merges into kinds block
        merged = dict(kinds_block or {})
        for key, val in loaded.items():
            if key == "templates" and "templates" in merged:
                merged["templates"] = {**merged["templates"], **val}
            else:
                merged[key] = val
        kinds_block = merged
    store = project_root / "config" / "kind_entities.json"
    pk = ProjectKinds.from_config_dict(
        kinds_block if isinstance(kinds_block, dict) else {}
    )
    if store.is_file():
        entities = json.loads(store.read_text(encoding="utf-8"))
        # an empty ``entities`` map is falsy, so test for the key rather than the value
        rows = entities.get("entities", entities)
        for eid, edata in rows.items():
            pk.entities[str(eid)] = KindEntity.from_dict({**edata, "id": eid})
    return pk


def _write_json_catalogue(project_root: Path, kinds: ProjectKinds) -> None:
    cfg_path = project_root / "curioshelf.json"
    data: dict[str, Any] = {}
    if cfg_path.is_file():
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    data["kinds"] = kinds.to_config_dict()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    store = project_root / "config" / "kind_entities.json"
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(
        json.dumps(
            {"entities": {eid: e.to_dict() for eid, e in kinds.entities.items()}},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def read_project_kinds(project_root: Path) -> ProjectKinds:
    """The project's catalogue: from its sqlite universe, migrating the older JSON files on first read."""
    from curioshelf.kinds import sqlite_store as sq

    project_root = Path(project_root)
    if sq.has_catalogue(project_root):
        return sq.load(project_root)
    legacy = _read_json_catalogue(project_root)
    if (project_root / "config" / "kind_entities.json").is_file():
        try:
            sq.migrate_legacy(project_root, legacy)
        except OSError:
            pass  # read-only volume: serve the JSON as it is
    return legacy


def write_project_kinds(project_root: Path, kinds: ProjectKinds) -> None:
    """Write the catalogue to the project's sqlite universe (one transaction)."""
    from curioshelf.kinds import sqlite_store as sq

    sq.save(Path(project_root), kinds)
