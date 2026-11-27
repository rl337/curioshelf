"""Ingest a universe manifest (universes/<id>/universe.json) as an ingest root."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from curioshelf.c23s.authz import Principal
from curioshelf.c23s.vcs.repository import Repository, VcsError

TEXT_FORMATS = {"fountain", "txt", "md", "markdown", "text"}

_PG_START = re.compile(
    r"^\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*\s*$", re.M | re.I
)
_PG_END = re.compile(
    r"^\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*\s*$", re.M | re.I
)


def strip_gutenberg(text: str) -> tuple[str, bool]:
    """Keep only the work between Project Gutenberg's START/END markers."""
    start, end = _PG_START.search(text), _PG_END.search(text)
    if not start or not end or end.start() <= start.end():
        return text, False
    return text[start.end() : end.start()].strip("\r\n") + "\n", True


def _format_of(src: dict[str, Any], path: Path) -> str:
    fmt = str(src.get("format") or "").lower()
    if fmt.startswith("pdf"):
        return "pdf"
    if fmt:
        return fmt
    ext = path.suffix.lower().lstrip(".")
    return {"md": "md", "txt": "txt", "fountain": "fountain"}.get(ext, ext or "bin")


def manifest_records(
    universe_dir: Path,
    *,
    repo_root: Path,
    allow_missing: bool = False,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Build source/media record bodies from a universe manifest.

    Returns (records, problems). Text formats become ``source`` records holding the full
    text; binaries go to CAS as ``media`` records, plus a ``source`` record pointing at the
    media.
    """
    manifest = json.loads((universe_dir / "universe.json").read_text(encoding="utf-8"))
    base = repo_root if manifest.get("path_root") == "repo" else universe_dir
    lock_path = universe_dir / "sources.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8")) if lock_path.is_file() else {}
    records: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    for src in manifest.get("sources", []):
        sid = src["source_id"]
        if src.get("enabled", True) is False:
            continue
        path = base / src["path"]
        if not path.is_file():
            problems.append(f"missing {sid}: {path}")
            continue
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        want = (lock.get(sid) or {}).get("sha256")
        if want and want != digest:
            problems.append(f"checksum mismatch {sid}: lock {want[:12]}… != {digest[:12]}…")
            continue
        fmt = _format_of(src, path)
        retells = {"retells": f"source:{src['retells']}"} if src.get("retells") else {}
        common = {
            "title": src.get("title") or sid,
            "role": src.get("role") or "narrative_source",
            "format": fmt,
            "sha256": digest,
            "manifest_source_id": sid,
            "ingest": bool(src.get("ingest", True)),
            **retells,
            "provenance": {
                k: src[k]
                for k in (
                    "author",
                    "rights",
                    "url",
                    "catalog",
                    "ebook",
                    "derived_from",
                    "derivation",
                    "note",
                    "pages",
                )
                if k in src
            },
        }
        if fmt in TEXT_FORMATS:
            text = data.decode("utf-8-sig").replace("\r\n", "\n")
            if src.get("kind") == "gutenberg":
                text, stripped = strip_gutenberg(text)
                if not stripped:
                    problems.append(f"{sid}: Project Gutenberg START/END markers not found")
                    continue
                common["provenance"]["stripped"] = (
                    "Project Gutenberg license header/footer (sha256 is of the raw file)"
                )
            records[f"source:{sid}"] = {**common, "text": text, "chars": len(text)}
        else:
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            records[f"media:{sid}"] = Repository.media_body(
                data, mime=mime, title=common["title"], role="source_original", filename=path.name
            )
            records[f"source:{sid}"] = {**common, "media": f"media:{sid}"}
    if manifest.get("ingest_notes"):
        records[f"source:{manifest['universe_id']}-ingest-notes"] = {
            "title": f"{manifest.get('display_name', manifest['universe_id'])}: ingest notes",
            "role": "notes",
            "format": "md",
            "text": "\n".join(f"- {n}" for n in manifest["ingest_notes"]) + "\n",
            "ingest": True,
            "provenance": {"from": "universe.json ingest_notes"},
        }
    if problems and not allow_missing:
        raise VcsError("cannot ingest:\n  " + "\n  ".join(problems))
    return records, problems


def ingest_universe(
    repo: Repository,
    principal: Principal,
    universe_dir: Path,
    *,
    repo_root: Path,
    ref_name: str | None = None,
    allow_missing: bool = False,
    set_main: bool = True,
) -> dict[str, Any]:
    manifest = json.loads((universe_dir / "universe.json").read_text(encoding="utf-8"))
    uid = manifest["universe_id"]
    records, problems = manifest_records(
        universe_dir, repo_root=repo_root, allow_missing=allow_missing
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    ref = ref_name or f"ingest/{uid}-{stamp}"
    cid = repo.ingest_root(
        principal,
        records=records,
        ref_name=ref,
        message=f"ingest {uid}: {len(records)} records",
        inputs={"manifest": f"universes/{uid}/universe.json", "skipped": problems},
        also_ref="main" if set_main else None,
    )
    return {
        "universe": uid,
        "commit": cid,
        "ref": ref,
        "records": sorted(records),
        "skipped": problems,
    }
