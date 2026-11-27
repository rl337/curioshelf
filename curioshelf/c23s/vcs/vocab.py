"""Base vocabulary (design-story-record §3.2–3.6) + per-universe refinements.

Every term is a dotted path ``<axis>.<value>[.<refinement>…]``. Engine rules match on
ancestors, so a universe may refine ``enclosure.interior`` into
``enclosure.interior.vehicle_cabin`` (a ``vocab_term`` record) without engine changes.
Every axis also accepts ``unknown``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

BASE_AXES: dict[str, tuple[str, ...]] = {
    # kinds
    "kind": ("agent", "collective", "place", "thing", "look", "concept"),
    # place facets
    "enclosure": ("interior", "exterior", "threshold", "non_physical"),
    "place_scale": ("world", "region", "settlement", "site", "structure", "room", "spot"),
    "fixity": ("fixed", "mobile"),
    "reality": ("literal", "inner"),
    # thing facets
    "mobility": ("carried", "worn", "fixed", "set_dressing"),
    "thing_scale": ("hand", "body", "furniture", "architectural"),
    "thing_multiplicity": ("unique", "type"),
    # agent / collective facets
    "embodiment": ("human", "humanoid", "creature", "non_physical"),
    "agent_multiplicity": ("individual", "type"),
    "visibility": ("uniformed", "mixed", "crowd"),
    # look facets
    "look_domain": ("ecology", "atmosphere", "vernacular", "costume", "palette"),
    "look_scope": ("exterior", "interior", "both"),
    # relations
    "relation": (
        "part_of",
        "connects",
        "at",
        "at_also",
        "located_at",
        "carried_by",
        "owned_by",
        "worn_by",
        "member_of",
        "styled_by",
        "alias_of",
        "frames",
        "memory_of",
        "vision_of",
        "state_of",
        "causes",
        "enables",
        "reveals",
        "retells",
    ),
    # per-scene conditions
    "reality_frame": ("literal", "memory", "flashback", "vision", "dream", "inner"),
    "continuity": ("cut", "continuous", "later", "same_time", "days_later"),
    # production layer
    "liberty_kind": (
        "cut",
        "compress",
        "merge",
        "reorder",
        "add",
        "alter",
        "resolve_conflict",
        "rename",
        "relocate",
    ),
    "fact_status": ("observed", "inferred", "proposed", "accepted"),
}

# entity record type → facet key → axis
FACETS_BY_TYPE: dict[str, dict[str, str]] = {
    "place": {
        "enclosure": "enclosure",
        "scale": "place_scale",
        "fixity": "fixity",
        "reality": "reality",
    },
    "thing": {
        "mobility": "mobility",
        "scale": "thing_scale",
        "multiplicity": "thing_multiplicity",
    },
    "agent": {"embodiment": "embodiment", "multiplicity": "agent_multiplicity"},
    "collective": {"visibility": "visibility"},
    "look": {"domain": "look_domain", "scope": "look_scope"},
    "concept": {},
}

SCENE_CONDITION_AXES: dict[str, str] = {
    "reality_frame": "reality_frame",
    "enclosure_here": "enclosure",
    "continuity": "continuity",
}

# Relations whose endpoints must be specific record types (from, to)
RELATION_ENDPOINTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "part_of": (("place",), ("place",)),
    "connects": (("place",), ("place",)),
    "at": (("scene",), ("place",)),
    "at_also": (("scene",), ("place",)),
    "located_at": (("thing", "place"), ("place",)),
    "carried_by": (("thing",), ("agent",)),
    "owned_by": (("thing", "place"), ("agent", "collective")),
    "worn_by": (("thing",), ("agent",)),
    "member_of": (("agent",), ("collective",)),
    "styled_by": (("place", "collective", "thing", "agent"), ("look",)),
    "frames": (("scene", "place"), ("place", "scene")),
    "memory_of": (("scene", "place"), ("place", "scene")),
    "vision_of": (("scene", "place"), ("place", "scene")),
    "state_of": (("state",), ("agent", "collective", "place", "thing", "look")),
    "causes": (("event",), ("event",)),
    "enables": (("event",), ("event",)),
    "reveals": (("event", "scene"), ("event", "agent", "place", "thing", "concept")),
    # a scene/event in one telling corresponds to one in another telling of the same story
    "retells": (("scene", "event"), ("scene", "event")),
}

PLACE_SCALE_ORDER = {v: i for i, v in enumerate(BASE_AXES["place_scale"])}

# Light / time-of-day language never belongs in a Look's identity (review #3).
LIGHT_TOKENS = frozenset(
    {
        "moon",
        "moonlit",
        "moonlight",
        "sun",
        "sunlit",
        "sunlight",
        "daylight",
        "dawn",
        "dusk",
        "night",
        "noon",
        "midnight",
        "sunset",
        "sunrise",
        "twilight",
        "morning",
        "afternoon",
        "evening",
        "lit",
        "lighting",
        "backlight",
        "backlit",
        "candlelit",
        "lamplit",
        "firelit",
        "glow",
        "glowing",
    }
)

# Multi-word light/time language. Bare "light" is not a token: "light grey stone" is a
# palette, not lighting.
LIGHT_PHRASES = ("golden hour", "blue hour", "magic hour", "time of day", "rim light", "key light")


def light_language(texts: Iterable[str]) -> list[str]:
    """Light/time words and phrases found in ``texts`` (sorted, de-duplicated)."""
    joined = " ".join(texts).lower()
    words = set(re.findall(r"[a-z]+", joined))
    flat = " ".join(re.findall(r"[a-z]+", joined))
    hits = (words & LIGHT_TOKENS) | {p for p in LIGHT_PHRASES if f" {p} " in f" {flat} "}
    return sorted(hits)


class Vocabulary:
    """Base terms + refinements (``vocab_term`` record bodies)."""

    def __init__(self, refinements: Iterable[dict] | None = None) -> None:
        self.parent: dict[str, str | None] = {}
        for axis, values in BASE_AXES.items():
            self.parent[axis] = None
            self.parent[f"{axis}.unknown"] = axis
            for v in values:
                self.parent[f"{axis}.{v}"] = axis
        self.errors: list[str] = []
        pending = [dict(r) for r in (refinements or [])]
        # Refinements may arrive in any order; resolve iteratively.
        progressed = True
        while pending and progressed:
            progressed = False
            for r in list(pending):
                term, parent = str(r.get("term") or ""), str(r.get("parent") or "")
                if parent in self.parent:
                    if not term.startswith(parent + "."):
                        self.errors.append(f"vocab term {term!r} must extend its parent {parent!r}")
                    else:
                        self.parent[term] = parent
                    pending.remove(r)
                    progressed = True
        for r in pending:
            self.errors.append(
                f"vocab term {r.get('term')!r}: parent {r.get('parent')!r} does not resolve"
            )

    def resolves(self, axis: str, value: str) -> bool:
        return f"{axis}.{value}" in self.parent

    def ancestors(self, axis: str, value: str) -> list[str]:
        """['enclosure.interior.vehicle_cabin', 'enclosure.interior', 'enclosure']"""
        out = []
        cur: str | None = f"{axis}.{value}"
        while cur is not None and cur in self.parent:
            out.append(cur)
            cur = self.parent[cur]
        return out

    def base_value(self, axis: str, value: str) -> str | None:
        """Nearest base (engine-known) value for a possibly refined value."""
        for term in self.ancestors(axis, value):
            parts = term.split(".")
            if len(parts) == 2 and parts[1] in BASE_AXES.get(axis, ()):
                return parts[1]
        return None

    def matches(self, axis: str, value: str, base: str) -> bool:
        """True if value is base or a refinement of it."""
        return f"{axis}.{base}" in self.ancestors(axis, value)
