"""Locales and strings in the catalogue: the registry, the one resolver, completeness and per-locale export.

CurioShelf stores and measures text; it does not interpret grammar.  A *locale* record names a language, its fallback, its
direction, the plural categories a complete translation needs and the extra selectors it uses.  A *string* is identified by
``(key, variant, locale)``; the variant is an opaque selector path such as ``one`` or ``woman.other``.  Everything that
asks "what does this locale show for this string, and is that good enough?" goes through :func:`resolve`, so display,
completeness and export cannot disagree (the object model's "one resolver").

Origins reported by :func:`resolve`:

* ``own``      the locale has the string and it was made against the current source text
* ``stale``    the locale has it but the source text changed since (needs review; still shown)
* ``fallback`` the locale lacks it; the nearest locale on its chain that has it supplies it (a work item, not a success)
* ``base``     like ``fallback`` but the locale is an *overlay* (a sparse layer such as ``en-US-tts``): not a gap
* ``missing``  nothing on the chain has it
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from curioshelf.project_kinds import ProjectKinds

STATES = ("source", "machine", "model-reviewed", "disputed", "human-reviewed")
PLURAL_CATEGORIES = ("zero", "one", "two", "few", "many", "other")
DIRECTIONS = ("ltr", "rtl")
PLACEHOLDER = re.compile(r"\{[\^]?[a-zA-Z_][a-zA-Z0-9_]*(?::[a-zA-Z0-9_.]+)?\}")


def normalise_locale(tag: str) -> str:
    """``pt_pt`` / ``PT-pt`` -> ``pt-PT``; ``en_us_tts`` -> ``en-US-tts``.  Language lower, script Title, region UPPER."""
    parts = [p for p in str(tag).strip().replace("_", "-").split("-") if p]
    out: list[str] = []
    for i, p in enumerate(parts):
        if i == 0:
            out.append(p.lower())
        elif len(p) == 4 and p.isalpha():
            out.append(p.title())
        elif (len(p) == 2 and p.isalpha()) or (len(p) == 3 and p.isdigit()):
            out.append(p.upper())
        else:
            out.append(p.lower())
    return "-".join(out)


def hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def split_key(host_key: str) -> tuple[str, str]:
    """``items.x.count#few`` -> (``items.x.count``, ``few``); a key with no ``#`` has the empty variant."""
    key, _, variant = host_key.partition("#")
    return key, variant


def join_key(key: str, variant: str) -> str:
    return f"{key}#{variant}" if variant else key


def placeholders(text: str) -> list[str]:
    return sorted(PLACEHOLDER.findall(text))


# -- registry ---------------------------------------------------------------------------------------------------------


def source_locale(kinds: ProjectKinds) -> str | None:
    found = sorted(i for i, d in kinds.locales.items() if d.get("source"))
    return found[0] if found else None


def chain(kinds: ProjectKinds, locale: str) -> list[str]:
    """``locale`` then its fallbacks, nearest first.  A cycle or an unknown fallback ends the chain."""
    out: list[str] = []
    cur: str | None = locale
    while cur and cur not in out and cur in kinds.locales:
        out.append(cur)
        cur = kinds.locales[cur].get("fallback")
    return out


def registry_problems(kinds: ProjectKinds) -> list[str]:
    """What is wrong with the registry as a whole (checked after an import, when every locale is known)."""
    if not kinds.locales:
        return []
    problems: list[str] = []
    sources = sorted(i for i, d in kinds.locales.items() if d.get("source"))
    if len(sources) != 1:
        problems.append(f"exactly one locale must be the source, found {sources or 'none'}")
    for lid, d in sorted(kinds.locales.items()):
        fb = d.get("fallback")
        if fb and fb not in kinds.locales:
            problems.append(f"locale {lid} falls back to {fb}, which is not declared")
        elif fb:
            seen, cur = {lid}, fb
            while cur:
                if cur in seen:
                    problems.append(f"locale {lid} has a fallback cycle through {cur}")
                    break
                seen.add(cur)
                cur = kinds.locales.get(cur, {}).get("fallback")
        if d.get("source") and d.get("fallback"):
            problems.append(f"the source locale {lid} cannot have a fallback")
    return problems


# -- the resolver -----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Resolved:
    text: str | None
    origin: str  # own | stale | fallback | base | missing
    locale: str | None  # the locale the text came from
    state: str | None = None  # review state of that string


def string(kinds: ProjectKinds, key: str, variant: str, locale: str) -> dict[str, Any] | None:
    return kinds.strings.get((key, variant, locale))


def is_stale(kinds: ProjectKinds, key: str, variant: str, locale: str) -> bool:
    src = source_locale(kinds)
    row = string(kinds, key, variant, locale)
    if row is None or src is None or locale == src:
        return False
    current = string(kinds, key, variant, src)
    if current is None:
        return False  # the source string is gone: an orphan, reported elsewhere, not "stale"
    return row.get("source_hash") != hash_text(current["text"])


def resolve(kinds: ProjectKinds, key: str, variant: str, locale: str) -> Resolved:
    overlay = bool(kinds.locales.get(locale, {}).get("overlay"))
    for i, loc in enumerate(chain(kinds, locale) or [locale]):
        row = string(kinds, key, variant, loc)
        if row is None:
            continue
        if i == 0:
            return Resolved(row["text"], "stale" if is_stale(kinds, key, variant, loc) else "own", loc, row.get("state"))
        return Resolved(row["text"], "base" if overlay else "fallback", loc, row.get("state"))
    return Resolved(None, "missing", None)


# -- completeness -----------------------------------------------------------------------------------------------------


def expected(kinds: ProjectKinds, locale: str) -> list[tuple[str, str]]:
    """The (key, variant) pairs ``locale`` needs: every source string, with plural variants replaced by the categories
    the locale's registry entry demands (so Russian needs one/few/many/other for a key English gives one/other)."""
    src = source_locale(kinds)
    if src is None:
        return []
    cats = [c for c in kinds.locales.get(locale, {}).get("plurals") or [] if c in PLURAL_CATEGORIES]
    out: set[tuple[str, str]] = set()
    plural_groups: dict[tuple[str, str], bool] = {}
    for key, variant, loc in kinds.strings:
        if loc != src:
            continue
        head, _, last = variant.rpartition(".")
        if cats and last in PLURAL_CATEGORIES:
            plural_groups[(key, head)] = True
        else:
            out.add((key, variant))
    for key, head in plural_groups:
        for c in cats:
            out.add((key, f"{head}.{c}" if head else c))
    return sorted(out)


def completeness(kinds: ProjectKinds, locale: str) -> dict[str, Any]:
    """Counts and the work list for one locale.  Overlays have no gaps by definition."""
    src = source_locale(kinds)
    counts = {"own": 0, "stale": 0, "fallback": 0, "missing": 0}
    work: list[dict[str, str]] = []
    if src is None or locale == src or kinds.locales.get(locale, {}).get("overlay"):
        total = sum(1 for k in kinds.strings if k[2] == locale)
        return {"locale": locale, "expected": total, **counts, "own": total, "work": work}
    pairs = expected(kinds, locale)
    for key, variant in pairs:
        r = resolve(kinds, key, variant, locale)
        what = r.origin
        counts[what] += 1
        if what != "own":
            work.append({"key": join_key(key, variant), "needs": what})
    return {"locale": locale, "expected": len(pairs), **counts, "work": work}


def orphans(kinds: ProjectKinds, locale: str) -> list[str]:
    """Strings in ``locale`` whose source string no longer exists (the key was removed or renamed in the source)."""
    src = source_locale(kinds)
    if src is None or locale == src:
        return []
    out = []
    for key, variant, loc in kinds.strings:
        if loc != locale:
            continue
        if (key, variant, src) in kinds.strings:
            continue
        head, _, last = variant.rpartition(".")
        if last in PLURAL_CATEGORIES and any(
            k == key and v.rpartition(".")[0] == head and v.rpartition(".")[2] in PLURAL_CATEGORIES
            for k, v, s in kinds.strings
            if s == src
        ):
            continue  # a plural category the source language lacks (few/many): fine
        out.append(join_key(key, variant))
    return sorted(out)


def completeness_all(kinds: ProjectKinds) -> list[dict[str, Any]]:
    return [{k: v for k, v in completeness(kinds, loc).items() if k != "work"} for loc in sorted(kinds.locales)]


# -- export -----------------------------------------------------------------------------------------------------------


def export_table(kinds: ProjectKinds, locale: str, *, effective: bool = False, include_stale: bool = True) -> dict[str, str]:
    """``{key#variant: text}`` for one locale, sorted: the shape the host's own ``l10n/<locale>.json`` already has.

    By default only the locale's own strings (stale ones included, since they are still the best text we have); with
    ``effective`` every string the source has, filled from the fallback chain."""
    out: dict[str, str] = {}
    if effective:
        keys = {(k, v) for k, v, loc in kinds.strings if loc == source_locale(kinds)} | set(expected(kinds, locale))
        for key, variant in keys:
            r = resolve(kinds, key, variant, locale)
            if r.text is not None and (include_stale or r.origin != "stale"):
                out[join_key(key, variant)] = r.text
    else:
        for (key, variant, loc), row in kinds.strings.items():
            if loc != locale:
                continue
            if not include_stale and is_stale(kinds, key, variant, loc):
                continue
            out[join_key(key, variant)] = row["text"]
    return {k: out[k] for k in sorted(out)}


def view(kinds: ProjectKinds, locale: str, *, origin: str = "", scope: str = "", q: str = "", offset: int = 0, limit: int = 200) -> dict[str, Any]:
    """The rows a person reviews for one locale: key, source text, the effective text, where it came from and its state.

    ``origin`` filters to own | stale | fallback | base | missing; ``scope`` to the key's first segment; ``q`` to a substring
    of the key or either text.  Source and overlay locales list the strings they hold."""
    src = source_locale(kinds)
    direct = locale == src or bool(kinds.locales.get(locale, {}).get("overlay"))
    pairs = sorted((key, var) for key, var, lc in kinds.strings if lc == locale) if direct else expected(kinds, locale)
    scopes = sorted({key.split(".", 1)[0] for key, _ in pairs})
    needle = q.lower()
    rows: list[dict[str, Any]] = []
    for key, var in pairs:
        if scope and key.split(".", 1)[0] != scope:
            continue
        r = resolve(kinds, key, var, locale)
        if origin and r.origin != origin:
            continue
        base = string(kinds, key, var, src) if src else None
        if base is None and src:
            head, _, last = var.rpartition(".")
            base = string(kinds, key, f"{head}.other" if head else "other", src)
        source_text = base["text"] if base else None
        if needle and needle not in key.lower() and needle not in (source_text or "").lower() and needle not in (r.text or "").lower():
            continue
        own = string(kinds, key, var, locale)
        rows.append({"key": join_key(key, var), "source": source_text, "text": r.text, "origin": r.origin, "from": r.locale,
                     "state": r.state, "entity": (own or base or {}).get("entity")})
    limit = max(1, min(limit, 1000))
    return {"locale": locale, "source": src, "total": len(rows), "offset": offset, "scopes": scopes, "rows": rows[offset:offset + limit]}
