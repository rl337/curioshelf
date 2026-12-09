"""Repair operations: turn facets into objects, objects back into facets, and link or unlink entities.

An *object* is one entity whose looks are *variants*; a variant's cells are named ``<variant>.<view>`` and its extras
(notes, tier, anything that belonged to the row it came from) sit in ``metadata["variants"][<variant>]``.  These functions
change a :class:`ProjectKinds` in memory and report what moved; the caller decides whether to keep it (dry run or commit),
persists it and records the change set.  Nothing here knows about any one game.
"""

from __future__ import annotations

import copy
import re
import threading
from dataclasses import dataclass, field
from typing import Any

from curioshelf.project_kinds import KindEntity, ProjectKinds

WRITE_LOCK = threading.RLock()  # one writer at a time: imports, repairs and the desk all go through it

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")  # variant and relation names: no dot (the dot is the separator)
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")


class RepairError(ValueError):
    """The operation cannot be done; the message says why and nothing was changed."""


@dataclass
class Outcome:
    counts: dict[str, dict[str, int]] = field(default_factory=dict)
    changes: list[dict[str, str]] = field(default_factory=list)

    def bump(self, rtype: str, what: str, key: str) -> None:
        row = self.counts.setdefault(rtype, {"created": 0, "updated": 0, "unchanged": 0, "deleted": 0})
        row[what] += 1
        self.changes.append({"type": rtype, "what": what, "key": key})


def _need(kinds: ProjectKinds, eid: str) -> KindEntity:
    ent = kinds.entities.get(eid)
    if ent is None:
        raise RepairError(f"no such entity {eid!r}")
    return ent


def _check_id(value: str, what: str) -> str:
    if not isinstance(value, str) or not _ID.match(value):
        raise RepairError(f"{what} {value!r} is not a valid id (letters, digits, _ . : -)")
    return value


def _check_name(value: str, what: str) -> str:
    if not isinstance(value, str) or not _NAME.match(value):
        raise RepairError(f"{what} {value!r} must be letters, digits, _ or - (no dots)")
    return value


def _filled(ent: KindEntity) -> dict[str, Any]:
    return {s: c for s, c in ent.states.items() if c}


def _stamp(cell: dict[str, Any], changeset: str | None) -> dict[str, Any]:
    cell = dict(cell)
    if changeset:
        cell["changeset"] = changeset
    return cell


def _variants_meta(ent: KindEntity) -> dict[str, Any]:
    meta = ent.metadata.get("variants")
    return meta if isinstance(meta, dict) else {}


def _weakest(kinds: ProjectKinds, statuses: list[str]) -> str:
    ladder = list(kinds.status_ladder)
    return min(statuses, key=lambda s: ladder.index(s) if s in ladder else 0)


def _repoint(kinds: ProjectKinds, old: set[str], new: str, out: Outcome, skip: set[str]) -> None:
    """Links that pointed at a merged-away entity now point at the object."""
    for ent in kinds.entities.values():
        links = ent.metadata.get("links")
        if ent.id in skip or not isinstance(links, dict):
            continue
        hit = {k: v for k, v in links.items() if v in old}
        if hit:
            ent.metadata["links"] = {k: (new if v in old else v) for k, v in links.items()}
            out.bump("entity", "updated", ent.id)


def merge_into_object(
    kinds: ProjectKinds, *, object_id: str, members: list[dict[str, str]], changeset: str | None = None
) -> Outcome:
    """Fold several entities into one object, each becoming a variant.

    ``members`` is ``[{"entity": "robin-walk-1", "variant": "walk-1"}, ...]``.  If ``object_id`` is already an entity
    that is not a member, the members join it as new variants; if it is one of the members, that member is rewritten in
    place.  Every member must be the same kind and must not itself have variants.
    """
    out = Outcome()
    _check_id(object_id, "object id")
    if not members:
        raise RepairError("name at least one entity to merge")
    seen_v, seen_e = set(), set()
    for m in members:
        eid, var = m.get("entity"), _check_name(m.get("variant", ""), "variant")
        if eid in seen_e:
            raise RepairError(f"{eid!r} is listed twice")
        if var in seen_v:
            raise RepairError(f"two members would both be the variant {var!r}")
        seen_e.add(eid)
        seen_v.add(var)
        ent = _need(kinds, eid)
        if ent.variants():
            raise RepairError(f"{eid!r} already has variants; move its variants (move_variant) instead of merging it")
    member_ents = {m["entity"]: kinds.entities[m["entity"]] for m in members}
    kind_ids = {e.kind for e in member_ents.values()}
    target = kinds.entities.get(object_id)
    if target is not None and object_id not in member_ents:
        kind_ids.add(target.kind)
    if len(kind_ids) > 1:
        raise RepairError(f"members are different kinds: {sorted(kind_ids)}")
    kind = kind_ids.pop()

    base = target if target is not None and object_id not in member_ents else None
    if base is None:
        lead = member_ents.get(object_id) or next(iter(member_ents.values()))
        base = KindEntity(
            id=object_id,
            kind=kind,
            name=object_id,
            status=lead.status,
            metadata={k: copy.deepcopy(v) for k, v in lead.metadata.items() if k in ("category",)},
        )
    variants = dict(_variants_meta(base))
    states = {s: c for s, c in base.states.items() if c or "." not in s}
    statuses = [base.status] if target is not None and object_id not in member_ents else []
    for m in members:
        ent, var = member_ents[m["entity"]], m["variant"]
        extras = {k: copy.deepcopy(v) for k, v in ent.metadata.items() if k not in ("category", "variants")}
        if extras:
            variants[var] = extras
        for s, cell in _filled(ent).items():
            key = f"{var}.{s}"
            if states.get(key):
                raise RepairError(f"{object_id!r} already has a {key!r} cell")
            states[key] = _stamp(cell, changeset)
            out.bump("cell", "created", f"{object_id}/{key}")
        statuses.append(ent.status)
    # plain required-state placeholders on a variant object are noise
    states = {s: c for s, c in states.items() if c}
    if not any("." in s for s in states):  # a lone object with plain views still lists the views its kind requires
        for slot in kinds.templates[kind].required_states:
            states.setdefault(slot.name, None)
    meta = dict(base.metadata)
    if variants:
        meta["variants"] = {k: variants[k] for k in sorted(variants)}
    obj = KindEntity(id=object_id, kind=kind, name=base.name, status=_weakest(kinds, statuses), metadata=meta, states=states)

    gone = set(member_ents) - {object_id}
    for eid in sorted(gone):
        del kinds.entities[eid]
        out.bump("entity", "deleted", eid)
    existed = object_id in kinds.entities
    kinds.entities[object_id] = obj
    out.bump("entity", "updated" if existed else "created", object_id)
    _repoint(kinds, set(member_ents), object_id, out, skip={object_id})
    return out


def split_variant(
    kinds: ProjectKinds,
    *,
    object_id: str,
    variant: str,
    new_id: str | None = None,
    changeset: str | None = None,
) -> Outcome:
    """Pull one variant out of an object into an entity of its own (the reverse of a merge)."""
    out = Outcome()
    obj = _need(kinds, object_id)
    prefix = f"{variant}."
    cells = {s[len(prefix):]: c for s, c in obj.states.items() if c and s.startswith(prefix)}
    if not cells:
        raise RepairError(f"{object_id!r} has no variant {variant!r}")
    new_id = _check_id(new_id or f"{object_id}-{variant}", "new id")
    if new_id in kinds.entities:
        raise RepairError(f"an entity {new_id!r} already exists")
    extras = copy.deepcopy(_variants_meta(obj).get(variant) or {})
    meta = {k: v for k, v in obj.metadata.items() if k == "category"}
    meta.update(extras)
    states = {s: _stamp(c, changeset) for s, c in cells.items()}
    for slot in kinds.templates[obj.kind].required_states:
        states.setdefault(slot.name, None)
    kinds.entities[new_id] = KindEntity(id=new_id, kind=obj.kind, name=new_id, status=obj.status, metadata=meta, states=states)
    out.bump("entity", "created", new_id)
    for s in cells:
        out.bump("cell", "created", f"{new_id}/{s}")
    for s in [s for s in obj.states if s.startswith(prefix)]:
        del obj.states[s]
        out.bump("cell", "deleted", f"{object_id}/{s}")
    if variant in _variants_meta(obj):
        del obj.metadata["variants"][variant]
        if not obj.metadata["variants"]:
            del obj.metadata["variants"]
    out.bump("entity", "updated", object_id)
    return out


def rename_variant(kinds: ProjectKinds, *, object_id: str, variant: str, to: str, changeset: str | None = None) -> Outcome:
    out = Outcome()
    obj = _need(kinds, object_id)
    _check_name(to, "new variant name")
    prefix = f"{variant}."
    moving = [s for s in obj.states if s.startswith(prefix) and obj.states[s]]
    if not moving:
        raise RepairError(f"{object_id!r} has no variant {variant!r}")
    if to == variant:
        raise RepairError("the new name is the same as the old one")
    if any(s.startswith(f"{to}.") and obj.states[s] for s in obj.states):
        raise RepairError(f"{object_id!r} already has a variant {to!r}")
    for s in moving:
        obj.states[f"{to}.{s[len(prefix):]}"] = _stamp(obj.states.pop(s), changeset)
        out.bump("cell", "updated", f"{object_id}/{s}")
    vm = _variants_meta(obj)
    if variant in vm:
        vm[to] = vm.pop(variant)
        obj.metadata["variants"] = {k: vm[k] for k in sorted(vm)}
    out.bump("entity", "updated", object_id)
    return out


def move_variant(
    kinds: ProjectKinds,
    *,
    object_id: str,
    variant: str,
    to_object: str,
    as_variant: str | None = None,
    changeset: str | None = None,
) -> Outcome:
    """Move a variant to another object of the same kind (fixes a look filed under the wrong thing)."""
    out = Outcome()
    src, dst = _need(kinds, object_id), _need(kinds, to_object)
    if src is dst:
        raise RepairError("source and destination are the same object; use rename_variant")
    if src.kind != dst.kind:
        raise RepairError(f"{object_id!r} is a {src.kind!r} and {to_object!r} is a {dst.kind!r}")
    name = _check_name(as_variant or variant, "variant")
    prefix = f"{variant}."
    moving = [s for s in src.states if s.startswith(prefix) and src.states[s]]
    if not moving:
        raise RepairError(f"{object_id!r} has no variant {variant!r}")
    if dst.states and any(s.startswith(f"{name}.") and dst.states[s] for s in dst.states):
        raise RepairError(f"{to_object!r} already has a variant {name!r}")
    for s in moving:
        key = f"{name}.{s[len(prefix):]}"
        dst.states[key] = _stamp(src.states.pop(s), changeset)
        out.bump("cell", "deleted", f"{object_id}/{s}")
        out.bump("cell", "created", f"{to_object}/{key}")
    svm, dvm = _variants_meta(src), _variants_meta(dst)
    if variant in svm:
        dvm = dict(dvm)
        dvm[name] = svm.pop(variant)
        dst.metadata["variants"] = {k: dvm[k] for k in sorted(dvm)}
        if not svm:
            src.metadata.pop("variants", None)
    out.bump("entity", "updated", object_id)
    out.bump("entity", "updated", to_object)
    return out


def link(kinds: ProjectKinds, *, source: str, relation: str, target: str) -> Outcome:
    """Point ``source`` at ``target`` by name (``links[relation] = target``); replaces an existing link of that name."""
    out = Outcome()
    ent = _need(kinds, source)
    _need(kinds, target)
    _check_name(relation, "relation")
    links = dict(ent.metadata.get("links") or {})
    if links.get(relation) == target:
        out.bump("entity", "unchanged", source)
        return out
    links[relation] = target
    ent.metadata["links"] = dict(sorted(links.items()))
    out.bump("entity", "updated", source)
    return out


def unlink(kinds: ProjectKinds, *, source: str, relation: str) -> Outcome:
    out = Outcome()
    ent = _need(kinds, source)
    links = dict(ent.metadata.get("links") or {})
    if relation not in links:
        raise RepairError(f"{source!r} has no {relation!r} link")
    del links[relation]
    if links:
        ent.metadata["links"] = dict(sorted(links.items()))
    else:
        ent.metadata.pop("links", None)
    out.bump("entity", "updated", source)
    return out


OPERATIONS = {
    "merge_into_object": merge_into_object,
    "split_variant": split_variant,
    "rename_variant": rename_variant,
    "move_variant": move_variant,
    "link_entities": link,
    "unlink_entities": unlink,
}
_TAKES_CHANGESET = {"merge_into_object", "split_variant", "rename_variant", "move_variant"}


def apply_operation(kinds: ProjectKinds, verb: str, params: dict[str, Any], changeset: str | None) -> tuple[ProjectKinds, Outcome]:
    """Run ``verb`` on a copy of ``kinds``; return the copy and what changed (the caller keeps it or drops it)."""
    work = copy.deepcopy(kinds)
    kw = dict(params)
    if verb in _TAKES_CHANGESET:
        kw["changeset"] = changeset
    try:
        out = OPERATIONS[verb](work, **kw)
    except TypeError as exc:  # a missing or unknown parameter
        raise RepairError(f"bad parameters for {verb}: {exc}") from exc
    return work, out
