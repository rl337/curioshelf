"""Record types: aspects, validators, references (design-cms-versioned-core §2.1–2.2)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Callable

from curioshelf.c23s.vcs.canon import MISSING, pointer
from curioshelf.c23s.vcs.vocab import (
    FACETS_BY_TYPE,
    PLACE_SCALE_ORDER,
    RELATION_ENDPOINTS,
    SCENE_CONDITION_AXES,
    Vocabulary,
    light_language,
)

LAYERS = ("universe", "production")
_LOCAL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/\->]*$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")

Validator = Callable[[dict, "ValidationContext"], list]


@dataclass
class ValidationContext:
    vocab: Vocabulary


@dataclass(frozen=True)
class RecordType:
    name: str
    default_layer: str = "universe"
    # top-level keys whose children are each an addressable aspect
    map_aspects: tuple[str, ...] = ()
    required: tuple[str, ...] = ()
    validators: tuple[Validator, ...] = ()
    references: Callable[[dict], list] = field(default=lambda body: [])

    def aspects_of(self, *bodies: Any) -> list[str]:
        """Aspect pointers present in any of the given bodies (stable order)."""
        docs = [b for b in bodies if isinstance(b, dict)]
        keys: dict[str, None] = {}
        for body in docs:
            for key in body:
                keys.setdefault(key, None)
        out: list[str] = []
        for key in keys:
            vals = [b[key] for b in docs if key in b]
            # A map aspect expands to one aspect per child, but only while every
            # version holds an object there; otherwise the key is one aspect.
            if key in self.map_aspects and vals and all(isinstance(v, dict) for v in vals):
                subs: dict[str, None] = {}
                for v in vals:
                    for sub in v:
                        subs.setdefault(sub, None)
                out.extend(pointer(key, sub) for sub in subs)
            else:
                out.append(pointer(key))
        return out

    def validate(self, body: Any, ctx: ValidationContext) -> list[str]:
        if not isinstance(body, dict):
            return ["body must be a JSON object"]
        errs: list[str] = []
        layer = body.get("layer")
        if layer not in LAYERS:
            errs.append(f"layer must be one of {LAYERS}, got {layer!r}")
        for key in self.required:
            if body.get(key) in (None, "", [], {}):
                errs.append(f"missing required field {key!r}")
        for v in self.validators:
            errs.extend(v(body, ctx))
        return errs


_REGISTRY: dict[str, RecordType] = {}


def register_record_type(rt: RecordType) -> RecordType:
    _REGISTRY[rt.name] = rt
    return rt


def record_type(name: str) -> RecordType:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown record type {name!r}") from None


def record_types() -> list[str]:
    return sorted(_REGISTRY)


def split_record_id(record_id: str) -> tuple[str, str]:
    if ":" not in record_id:
        raise ValueError(f"record id {record_id!r} must be '<type>:<local id>'")
    rtype, local = record_id.split(":", 1)
    if rtype not in _REGISTRY:
        raise ValueError(f"record id {record_id!r}: unknown record type {rtype!r}")
    if not local or not _LOCAL_ID_RE.match(local):
        raise ValueError(f"record id {record_id!r}: invalid local id")
    return rtype, local


def with_defaults(record_id: str, body: dict[str, Any]) -> dict[str, Any]:
    rtype, _ = split_record_id(record_id)
    out = dict(body)
    out.setdefault("layer", record_type(rtype).default_layer)
    return out


# --- validators ---


def _facets(rtype: str) -> Validator:
    axes = FACETS_BY_TYPE[rtype]

    def check(body: dict, ctx: ValidationContext) -> list:
        errs = []
        facets = body.get("facets", {})
        if facets in (None, MISSING):
            return errs
        if not isinstance(facets, dict):
            return ["facets must be an object"]
        for key, val in facets.items():
            axis = axes.get(key)
            if axis is None:
                # unknown facet keys are allowed only via a refinement axis named in vocab
                if not ctx.vocab.resolves(key, "unknown"):
                    errs.append(f"facet {key!r} is not defined for {rtype}")
                    continue
                axis = key
            if not isinstance(val, str) or not ctx.vocab.resolves(axis, val):
                errs.append(f"facet {key}={val!r} does not resolve in vocabulary axis {axis!r}")
        return errs

    return check


def _anchors(body: dict, ctx: ValidationContext) -> list:
    a = body.get("anchors")
    if a is None:
        return []
    if not isinstance(a, list) or not all(isinstance(x, str) for x in a):
        return ["anchors must be a list of strings (source span / scene ids)"]
    return []


def _look_no_lighting(body: dict, ctx: ValidationContext) -> list:
    """Looks are ground/material/air language only; light & time belong to scenes."""
    texts = [str(body.get("name") or "")]
    inv = body.get("invariants") or []
    if isinstance(inv, list):
        texts.extend(str(x) for x in inv)
    hits = light_language(texts)
    return [f"look carries lighting/time language {hits}; put light on scenes"] if hits else []


def _scene_conditions(body: dict, ctx: ValidationContext) -> list:
    errs = []
    cond = body.get("conditions") or {}
    if not isinstance(cond, dict):
        return ["conditions must be an object"]
    for key, axis in SCENE_CONDITION_AXES.items():
        if key in cond and not ctx.vocab.resolves(axis, str(cond[key])):
            errs.append(f"conditions.{key}={cond[key]!r} does not resolve in {axis!r}")
    if "order" in body and not isinstance(body["order"], (int, float)):
        errs.append("order must be a number")
    return errs


def _relation(body: dict, ctx: ValidationContext) -> list:
    errs = []
    rel = str(body.get("relation") or "")
    if not ctx.vocab.resolves("relation", rel):
        errs.append(f"relation {rel!r} does not resolve in vocabulary")
    for end in ("from", "to"):
        rid = body.get(end)
        if not isinstance(rid, str) or ":" not in rid:
            errs.append(f"relation.{end} must be a record id")
    base = ctx.vocab.base_value("relation", rel) if not errs else None
    if base in RELATION_ENDPOINTS:
        allowed_from, allowed_to = RELATION_ENDPOINTS[base]
        ft, tt = str(body["from"]).split(":", 1)[0], str(body["to"]).split(":", 1)[0]
        if ft not in allowed_from:
            errs.append(f"{base}: 'from' must be one of {allowed_from}, got {ft}")
        if tt not in allowed_to:
            errs.append(f"{base}: 'to' must be one of {allowed_to}, got {tt}")
    if body.get("from") == body.get("to"):
        errs.append("relation endpoints must differ")
    return errs


def _enum(field_name: str, axis: str) -> Validator:
    def check(body: dict, ctx: ValidationContext) -> list:
        val = body.get(field_name)
        if val is None:
            return []
        return (
            []
            if ctx.vocab.resolves(axis, str(val))
            else [f"{field_name}={val!r} does not resolve in {axis!r}"]
        )

    return check


def _media(body: dict, ctx: ValidationContext) -> list:
    h = body.get("blob_hash")
    return (
        [] if isinstance(h, str) and _HEX64.match(h) else ["blob_hash must be a sha256 hex digest"]
    )


def _source(body: dict, ctx: ValidationContext) -> list:
    if not isinstance(body.get("text"), str) and not body.get("media"):
        return ["source needs text (CMS-held) or a media record reference"]
    return []


def _vocab_term(body: dict, ctx: ValidationContext) -> list:
    term, parent = str(body.get("term") or ""), str(body.get("parent") or "")
    if not term.startswith(parent + "."):
        return [f"term {term!r} must extend parent {parent!r}"]
    return []


def _refs(*keys: str, lists: tuple[str, ...] = ()) -> Callable[[dict], list]:
    def refs(body: dict) -> list:
        out = []
        for k in keys:
            v = body.get(k)
            if isinstance(v, str) and ":" in v:
                out.append(v)
        for k in lists:
            for v in body.get(k) or []:
                if isinstance(v, str) and ":" in v:
                    out.append(v)
        return out

    return refs


# --- registry (v1 types) ---

for _name in ("agent", "collective", "place", "thing", "look", "concept"):
    _validators: tuple = (_facets(_name), _anchors)
    if _name == "look":
        _validators = (*_validators, _look_no_lighting)
    register_record_type(
        RecordType(
            _name,
            map_aspects=("facets", "passes", "states"),
            required=("name",),
            validators=_validators,
        )
    )

register_record_type(
    RecordType(
        "source",
        required=("title", "role", "format"),
        validators=(_source,),
        references=_refs("media", "retells"),
    )
)
register_record_type(RecordType("media", required=("mime",), validators=(_media,)))
register_record_type(
    RecordType(
        "scene",
        map_aspects=("conditions",),
        validators=(_scene_conditions, _anchors),
        references=_refs("place", lists=("places_also", "cast", "things")),
    )
)
register_record_type(
    RecordType("event", validators=(_anchors,), references=_refs("scene", lists=("participants",)))
)
register_record_type(
    RecordType(
        "state",
        required=("entity", "label"),
        references=_refs("entity", "from_event", "to_event"),
    )
)
register_record_type(
    RecordType(
        "relation",
        required=("relation", "from", "to"),
        validators=(_relation,),
        references=_refs("from", "to"),
    )
)
register_record_type(
    RecordType(
        "liberty",
        default_layer="production",
        required=("kind", "rationale"),
        validators=(_enum("kind", "liberty_kind"), _enum("status", "fact_status")),
        references=_refs(lists=("record_refs",)),
    )
)
register_record_type(
    RecordType(
        "question",
        default_layer="production",
        required=("kind", "subjects"),
        references=_refs(lists=("subjects",)),
    )
)
register_record_type(
    RecordType(
        "brief", default_layer="production", map_aspects=("capacity",), required=("production_id",)
    )
)
register_record_type(
    RecordType("vocab_term", required=("term", "parent"), validators=(_vocab_term,))
)


# --- snapshot-level validation ---


def validate_snapshot(
    bodies: dict[str, dict[str, Any]],
    *,
    check_ids: Iterable[str] | None = None,
) -> dict[str, list[str]]:
    """Validate records (all, or check_ids) in the context of a whole snapshot.

    Returns {record_id: [errors]} for records with problems, plus "__snapshot__" for
    graph-level problems (containment cycles, multiple parents, scale inversions).
    """
    vocab = Vocabulary(b for rid, b in bodies.items() if rid.startswith("vocab_term:"))
    ctx = ValidationContext(vocab=vocab)
    ids = list(check_ids) if check_ids is not None else list(bodies)
    out: dict[str, list[str]] = {}
    if vocab.errors:
        out["__snapshot__"] = list(vocab.errors)
    for rid in ids:
        body = bodies.get(rid, MISSING)
        if body is MISSING:
            continue
        try:
            rtype, _ = split_record_id(rid)
        except ValueError as exc:
            out.setdefault(rid, []).append(str(exc))
            continue
        rt = record_type(rtype)
        errs = rt.validate(body, ctx)
        for ref in rt.references(body):
            if ref not in bodies:
                errs.append(f"references missing record {ref!r}")
        if errs:
            out.setdefault(rid, []).extend(errs)
    # containment tree: one parent each, acyclic, scale non-increasing toward leaves
    parent: dict[str, str] = {}
    for rid, body in bodies.items():
        if not rid.startswith("relation:") or not isinstance(body, dict):
            continue
        rel = str(body.get("relation") or "")
        if vocab.base_value("relation", rel) != "part_of" and rel != "part_of":
            continue
        child, par = body.get("from"), body.get("to")
        if child in parent and parent[child] != par:
            out.setdefault("__snapshot__", []).append(
                f"place {child!r} has more than one part_of parent ({parent[child]!r}, {par!r})"
            )
        parent[child] = par
    for start in parent:
        seen = {start}
        cur = parent.get(start)
        while cur is not None:
            if cur in seen:
                out.setdefault("__snapshot__", []).append(f"part_of cycle through {start!r}")
                break
            seen.add(cur)
            cur = parent.get(cur)
    for child, par in parent.items():
        cb, pb = bodies.get(child), bodies.get(par)
        if not isinstance(cb, dict) or not isinstance(pb, dict):
            continue
        cs = vocab.base_value("place_scale", str((cb.get("facets") or {}).get("scale", "unknown")))
        ps = vocab.base_value("place_scale", str((pb.get("facets") or {}).get("scale", "unknown")))
        if (
            cs in PLACE_SCALE_ORDER
            and ps in PLACE_SCALE_ORDER
            and PLACE_SCALE_ORDER[cs] < PLACE_SCALE_ORDER[ps]
        ):
            out.setdefault("__snapshot__", []).append(
                f"{child!r} (scale {cs}) is part_of smaller {par!r} (scale {ps})"
            )
    return out
