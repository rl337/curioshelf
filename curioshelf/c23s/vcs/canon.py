"""Canonical JSON, hashing, JSON pointers (versioned CMS core)."""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from typing import Any


class _Missing:
    """Sentinel for an absent record or aspect (distinct from JSON null)."""

    _inst = None

    def __new__(cls) -> _Missing:
        if cls._inst is None:
            cls._inst = super().__new__(cls)
        return cls._inst

    def __repr__(self) -> str:
        return "MISSING"

    def __bool__(self) -> bool:
        return False


MISSING: Any = _Missing()


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def object_hash(record_type: str, body: dict[str, Any]) -> str:
    data = f"{record_type}\n{canonical_json(body)}".encode()
    return hashlib.sha256(data).hexdigest()


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_iso(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def encode_opt(value: Any) -> str:
    """Encode a possibly-MISSING value for storage."""
    if value is MISSING:
        return canonical_json({"present": False})
    return canonical_json({"present": True, "value": value})


def decode_opt(raw: str | None) -> Any:
    if raw is None:
        return MISSING
    obj = json.loads(raw)
    return obj["value"] if obj.get("present") else MISSING


def same(a: Any, b: Any) -> bool:
    if a is MISSING or b is MISSING:
        return a is b
    return canonical_json(a) == canonical_json(b)


# --- JSON pointers (RFC 6901 subset: object keys only) ---


def _unescape(tok: str) -> str:
    return tok.replace("~1", "/").replace("~0", "~")


def _escape(tok: str) -> str:
    return tok.replace("~", "~0").replace("/", "~1")


def pointer(*keys: str) -> str:
    return "".join("/" + _escape(k) for k in keys)


def split_pointer(ptr: str) -> list[str]:
    if ptr == "":
        return []
    if not ptr.startswith("/"):
        raise ValueError(f"invalid JSON pointer {ptr!r}")
    return [_unescape(t) for t in ptr[1:].split("/")]


def get_ptr(doc: Any, ptr: str) -> Any:
    cur = doc
    for key in split_pointer(ptr):
        if not isinstance(cur, dict) or key not in cur:
            return MISSING
        cur = cur[key]
    return cur


def set_ptr(doc: dict[str, Any], ptr: str, value: Any) -> dict[str, Any]:
    """Return a copy of doc with ptr set (MISSING deletes). Creates parent objects."""
    keys = split_pointer(ptr)
    if not keys:
        if value is MISSING:
            raise ValueError("cannot delete the whole document via set_ptr")
        return copy.deepcopy(value)
    out = copy.deepcopy(doc)
    cur = out
    for key in keys[:-1]:
        nxt = cur.get(key)
        if not isinstance(nxt, dict):
            if value is MISSING:
                return out
            nxt = {}
            cur[key] = nxt
        cur = nxt
    if value is MISSING:
        cur.pop(keys[-1], None)
    else:
        cur[keys[-1]] = copy.deepcopy(value)
    return out
