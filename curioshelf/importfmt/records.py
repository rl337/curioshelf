"""Parse and validate a ``curioshelf-import/1`` stream (see IMPORT_FORMAT.md).

A stream is a sequence of YAML documents.  The first is the header; every other
document is one record (``kind``, ``entity`` or ``cell``).  Parsing is lazy per
document, so a stream is never held as one big tree by this module.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

import yaml

try:  # the C loader is several times faster on large streams
    _Loader = yaml.CSafeLoader
except AttributeError:  # pragma: no cover - libyaml not installed
    _Loader = yaml.SafeLoader

SPEC = "curioshelf-import/1"
SPEC2 = "curioshelf-import/2"  # /1 plus the locale and string records
SPECS = (SPEC, SPEC2)
RECORD_TYPES = ("kind", "entity", "cell", "locale", "string")
V2_RECORDS = ("locale", "string")
OPS = ("put", "delete")
SUPPORTED_ROLES = ("tip",)
_DIGEST = re.compile(r"^(?:sha256:)?([0-9a-f]{64})$")


@dataclass(frozen=True)
class Problem:
    """One validation failure or warning, located by document index and record key."""

    index: int
    key: str
    message: str

    def __str__(self) -> str:
        return f"document {self.index} [{self.key}]: {self.message}"


@dataclass
class Record:
    index: int
    type: str
    op: str
    data: dict[str, Any]

    @property
    def key(self) -> str:
        d = self.data
        if self.type == "cell":
            return f"cell:{d.get('entity')}/{d.get('state')}/{d.get('role', 'tip')}"
        if self.type == "string":
            v = f"#{d['variant']}" if d.get("variant") else ""
            return f"string:{d.get('key')}{v}@{d.get('locale')}"
        return f"{self.type}:{d.get('id')}"


@dataclass
class Stream:
    header: dict[str, Any] = field(default_factory=dict)
    records: list[Record] = field(default_factory=list)
    errors: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)


def normalise_digest(value: Any) -> str | None:
    """``sha256:<hex>`` or bare hex (any case) -> lowercase hex, else None."""
    m = _DIGEST.match(str(value).strip().lower())
    return m.group(1) if m else None


def parse_stream(source: str | Iterable[str]) -> Stream:
    """Parse text (or a file object) into a header and records; collect every problem."""
    out = Stream()
    docs: Iterator[Any] = iter(yaml.load_all(source, Loader=_Loader))
    index = 0
    while True:
        try:
            doc = next(docs)
        except StopIteration:
            break
        except yaml.YAMLError as exc:
            out.errors.append(Problem(index, "yaml", f"cannot parse: {exc}"))
            break
        if index == 0:
            _header(doc, out)
        elif doc is not None:  # an empty document (stray ``---``) is ignored
            _record(index, doc, out)
        index += 1
    if index == 0:
        out.errors.append(Problem(0, "header", "empty stream (no header document)"))
    return out


def _header(doc: Any, out: Stream) -> None:
    if not isinstance(doc, dict) or doc.get("spec") not in SPECS:
        out.errors.append(
            Problem(0, "header", f"first document must be a mapping with spec: {SPEC} or {SPEC2}")
        )
        return
    out.header = dict(doc)
    ladder = doc.get("status_ladder")
    if ladder is not None and (
        not isinstance(ladder, list)
        or not ladder
        or not all(isinstance(s, str) for s in ladder)
    ):
        out.errors.append(
            Problem(0, "header", "status_ladder must be a non-empty list of strings")
        )


def _record(index: int, doc: Any, out: Stream) -> None:
    if not isinstance(doc, dict):
        out.errors.append(Problem(index, "?", "record must be a mapping"))
        return
    rtype = doc.get("record")
    if rtype not in RECORD_TYPES:
        out.errors.append(
            Problem(
                index, "?", f"record must be one of {list(RECORD_TYPES)}, got {rtype!r}"
            )
        )
        return
    if rtype in V2_RECORDS and out.header.get("spec") != SPEC2:
        out.errors.append(Problem(index, "?", f"{rtype} records need spec: {SPEC2} in the header"))
        return
    op = doc.get("op", "put")
    data = {k: v for k, v in doc.items() if k not in ("record", "op")}
    rec = Record(index=index, type=rtype, op=op, data=data)
    if op not in OPS:
        out.errors.append(
            Problem(index, rec.key, f"op must be one of {list(OPS)}, got {op!r}")
        )
        return
    problems = _check(rec)
    if problems:
        out.errors.extend(Problem(index, rec.key, p) for p in problems)
        return
    out.records.append(rec)
    for unknown in _unknown_fields(rec):
        out.warnings.append(
            Problem(index, rec.key, f"unknown field {unknown!r} ignored")
        )


_KIND_FIELDS = {"id", "label", "states", "metadata_keys"}
_LOCALE_FIELDS = {"id", "label", "fallback", "source", "dir", "plurals", "selectors", "overlay"}


def _unknown_fields(rec: Record) -> list[str]:
    # Entities and cells keep unknown fields (metadata / cell extras); kinds cannot.
    if rec.type == "kind":
        return sorted(set(rec.data) - _KIND_FIELDS)
    if rec.type == "locale":
        return sorted(set(rec.data) - _LOCALE_FIELDS)
    return []


def _check(rec: Record) -> list[str]:
    d = rec.data
    errs: list[str] = []
    if rec.type == "cell":
        for f in ("entity", "state"):
            if not isinstance(d.get(f), str) or not d.get(f):
                errs.append(f"{f} is required (non-empty string)")
        role = d.get("role", "tip")
        if role not in SUPPORTED_ROLES:
            errs.append(
                f"role {role!r} not supported in {SPEC} (supported: {list(SUPPORTED_ROLES)})"
            )
        if rec.op == "put":
            has_digest, has_file = "digest" in d, "file" in d
            if has_digest == has_file:
                errs.append("exactly one of digest or file is required")
            if has_digest and normalise_digest(d["digest"]) is None:
                errs.append(
                    "digest must be sha256:<64 hex> (write the sha256: prefix; bare hex must be quoted)"
                )
            if "sha256" in d and normalise_digest(d["sha256"]) is None:
                errs.append(
                    "sha256 must be 64 hex characters (quote it: an all-digit value is read by YAML as a number)"
                )
            if has_file and not isinstance(d["file"], str):
                errs.append("file must be a string path relative to the package folder")
            for f in ("media", "provenance"):
                if f in d and not isinstance(d[f], dict):
                    errs.append(f"{f} must be a mapping")
        return errs
    if rec.type == "string":
        return _check_string(rec)
    if not isinstance(d.get("id"), str) or not d.get("id"):
        errs.append("id is required (non-empty string)")
    if rec.op == "delete":
        return errs
    if rec.type == "locale":
        return errs + _check_locale(d)
    if rec.type == "kind":
        states = d.get("states", [])
        if not isinstance(states, list):
            errs.append("states must be a list of names or {name, media} mappings")
        else:
            for s in states:
                ok = isinstance(s, str) or (
                    isinstance(s, dict) and isinstance(s.get("name"), str)
                )
                if not ok:
                    errs.append(f"bad state entry {s!r}")
    else:  # entity
        if not isinstance(d.get("kind"), str) or not d.get("kind"):
            errs.append("kind is required (non-empty string)")
        if "metadata" in d and not isinstance(d["metadata"], dict):
            errs.append("metadata must be a mapping")
        if "links" in d and not (
            isinstance(d["links"], dict)
            and all(isinstance(v, str) for v in d["links"].values())
        ):
            errs.append("links must be a mapping of link name -> entity id")
    return errs


def _check_locale(d: dict[str, Any]) -> list[str]:
    from curioshelf.l10n.catalogue import DIRECTIONS, PLURAL_CATEGORIES

    errs: list[str] = []
    if d.get("dir", "ltr") not in DIRECTIONS:
        errs.append(f"dir must be one of {list(DIRECTIONS)}")
    for f in ("plurals", "selectors"):
        if f in d and not (isinstance(d[f], list) and all(isinstance(x, str) for x in d[f])):
            errs.append(f"{f} must be a list of strings")
    if isinstance(d.get("plurals"), list):
        bad = [c for c in d["plurals"] if c not in PLURAL_CATEGORIES]
        if bad:
            errs.append(f"plurals must come from {list(PLURAL_CATEGORIES)}, got {bad}")
    for f in ("source", "overlay"):
        if f in d and not isinstance(d[f], bool):
            errs.append(f"{f} must be true or false")
    if "fallback" in d and d["fallback"] is not None and not isinstance(d["fallback"], str):
        errs.append("fallback must be a locale id")
    return errs


def _check_string(rec: Record) -> list[str]:
    from curioshelf.l10n.catalogue import STATES

    d = rec.data
    errs: list[str] = []
    for f in ("key", "locale"):
        if not isinstance(d.get(f), str) or not d.get(f):
            errs.append(f"{f} is required (non-empty string)")
    if "variant" in d and not isinstance(d["variant"], str):
        errs.append("variant must be a string (a selector path such as one or woman.other)")
    if rec.op == "delete":
        return errs
    if not isinstance(d.get("text"), str):
        errs.append("text is required (a string; quote it if YAML would read it as another type)")
    if d.get("state", "machine") not in STATES:
        errs.append(f"state must be one of {list(STATES)}")
    if "source_hash" in d and not isinstance(d["source_hash"], str):
        errs.append("source_hash must be a string (quote it: an all-digit value is read by YAML as a number)")
    if "entity" in d and not isinstance(d["entity"], str):
        errs.append("entity must be an entity id")
    return errs
