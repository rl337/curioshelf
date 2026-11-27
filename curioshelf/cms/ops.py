"""Every CMS operation, once. The CLI and the test harness both call these through
``curioshelf.cms.core.execute``.

Write operations name their ref explicitly; nothing targets ``main`` unless asked.
"""

from __future__ import annotations

import json
import mimetypes
from pathlib import Path
from typing import Any

from curioshelf.c23s import cas
from curioshelf.c23s.vcs import MISSING, checkout, validate_snapshot
from curioshelf.c23s.vcs.canon import get_ptr
from curioshelf.c23s.vcs.ingest import ingest_universe, manifest_records
from curioshelf.cms.core import Context
from curioshelf.cms.spec import (
    EXIT_CONFLICT,
    EXIT_ERROR,
    Arg,
    Result,
    UsageError,
    op,
    parse_json_value,
)

def _j(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, default=str)


def _emit(data: Any) -> Result:
    return Result(data=data, out=[_j(data)])


def _write_out(path: str | None, text: str, r: Result, *, label: str | None = None) -> None:
    if path:
        Path(path).write_text(text, encoding="utf-8")
        r.say(label or path)
    else:
        r.out.extend(text.rstrip("\n").split("\n"))


# --- universe ingest + front-end runs -------------------------------------------------


@op(
    "ingest",
    "ingest a universe's sources once, as a new parentless root (UV-*)",
    Arg("universe", positional=True, help="universe id (universes/<id>/universe.json)"),
    Arg("path", help="universe directory (default: <repo>/universes/<id>)"),
    Arg("ref", help="ingest ref name (default ingest/<id>-<stamp>)"),
    Arg("allow_missing", switch=True, help="ingest what exists; report the rest"),
    Arg("no_main", switch=True, help="do not point main at the new root"),
    Arg("dry_run", switch=True, help="validate the manifest and list records only"),
    writes=True,
)
def op_ingest(ctx: Context, *, universe, path, ref, allow_missing, no_main, dry_run) -> Result:
    udir = Path(path) if path else ctx.universes_dir / universe
    if not (udir / "universe.json").is_file():
        raise FileNotFoundError(f"no universe.json in {udir}")
    if dry_run:
        records, problems = manifest_records(udir, repo_root=ctx.repo_root, allow_missing=True)
        r = Result(data={"records": sorted(records), "skipped": problems})
        for rid, body in sorted(records.items()):
            r.say(f"  {rid} {body.get('chars') or body.get('bytes') or ''}")
        for p in problems:
            r.say(f"  SKIP {p}")
        return r
    out = ingest_universe(
        ctx.repo(),
        ctx.who(),
        udir,
        repo_root=ctx.repo_root,
        ref_name=ref,
        allow_missing=allow_missing,
        set_main=not no_main,
    )
    r = Result(data=out)
    r.say(_j({k: out[k] for k in ("commit", "ref", "skipped")}))
    r.say(f"  {len(out['records'])} records")
    return r



# --- reading -------------------------------------------------------------------------


@op(
    "refs",
    "list branches, tags, ingest roots",
    Arg("kind", choices=("branch", "tag", "ingest_root")),
    Arg("all", switch=True, help="include archived refs"),
)
def op_refs(ctx: Context, *, kind, all) -> Result:
    rows = ctx.repo().refs(kind=kind, status=None if all else "active")
    r = Result(data=rows)
    for row in rows:
        r.say(
            f"{row['name']:<52} {row['kind']:<12} {row['commit_id']}  "
            f"{row['meta'].get('run_type') or ''}"
        )
    return r


@op(
    "log",
    "first-parent history",
    Arg("rev", positional=True),
    Arg("n", type=int, default=20, flag="-n"),
)
def op_log(ctx: Context, *, rev, n) -> Result:
    rows = ctx.repo().log(rev, limit=n)
    r = Result(data=rows)
    for c in rows:
        r.say(
            f"{c['commit_id']}  {c['created_at'][:19]}  {c['kind']:<9} {c['status']:<8} "
            f"{c['n_changes']:>5} changes  {c['author']}  {c['message']}"
        )
    return r


@op("commit", "one commit: parents, author, run inputs, changes, meta", Arg("rev", positional=True))
def op_commit(ctx: Context, *, rev) -> Result:
    return _emit(ctx.repo().commit_info(rev))


@op(
    "show",
    "one record (optionally one aspect, or its derivations)",
    Arg("rev", positional=True),
    Arg("record_id", positional=True),
    Arg("aspect", help="JSON pointer, e.g. /facets/scale"),
    Arg("derivations", switch=True, help="the sources (and hashes) this record derives from"),
)
def op_show(ctx: Context, *, rev, record_id, aspect, derivations) -> Result:
    repo = ctx.repo()
    if derivations:
        return _emit(repo.derivations(rev, record_id))
    body = repo.get(rev, record_id)
    if body is MISSING:
        return Result(code=EXIT_ERROR, data=None, err=[f"{record_id} not found at {rev}"])
    return _emit(get_ptr(body, aspect) if aspect else body)


@op(
    "ls",
    "list records (data: id → body)",
    Arg("rev", positional=True),
    Arg("type", help="record type, e.g. place"),
    Arg("layer"),
)
def op_ls(ctx: Context, *, rev, type, layer) -> Result:
    recs = ctx.repo().records(rev, rtype=type, layer=layer)
    r = Result(data=recs)
    for rid, b in recs.items():
        label = b.get("name") or b.get("title") or b.get("summary") or b.get("relation") or ""
        r.say(f"{rid:<60} {str(label)[:70]}")
    return r


@op(
    "diff",
    "records added/removed/changed (with aspects)",
    Arg("a", positional=True),
    Arg("b", positional=True),
)
def op_diff(ctx: Context, *, a, b) -> Result:
    d = ctx.repo().diff(a, b)
    r = Result(data=d)
    for rid in d["added"]:
        r.say(f"+ {rid}")
    for rid in d["removed"]:
        r.say(f"- {rid}")
    for rid, aspects in d["changed"].items():
        r.say(f"~ {rid}  {' '.join(aspects)}")
    r.note(f"{len(d['added'])} added, {len(d['removed'])} removed, {len(d['changed'])} changed")
    return r


@op("stale", "records and artifacts out of date at a ref", Arg("rev", positional=True))
def op_stale(ctx: Context, *, rev) -> Result:
    return _emit(ctx.repo().stale(rev))


@op(
    "align",
    "propose an id map between independently built heads",
    Arg("ours", positional=True),
    Arg("theirs", positional=True),
    Arg("threshold", type=float, default=0.6),
)
def op_align(ctx: Context, *, ours, theirs, threshold) -> Result:
    return _emit(ctx.repo().align(ours, theirs, threshold=threshold))


@op("work-areas", "runs, edits and stagings still open (in flight or interrupted)")
def op_work_areas(ctx: Context) -> Result:
    rows = ctx.repo().open_work_areas()
    r = Result(data=rows)
    for w in rows:
        r.say(
            f"{w['staging_id']}  {w['purpose']:<9} {w['status']:<8} "
            f"{w.get('target_ref') or w.get('new_head') or ''}  {w['owner']}"
        )
    return r


@op(
    "verify",
    "check every ref (or one): records validate, media bytes exist (VC-21)",
    Arg("rev", help="one ref or commit (default: every ref)"),
)
def op_verify(ctx: Context, *, rev) -> Result:
    repo = ctx.repo()
    revs = [rev] if rev else [row["name"] for row in repo.refs()]
    problems: dict[str, list[str]] = {}
    for name in revs:
        recs = repo.records(name)
        found = [f"{rid}: {e}" for rid, errs in validate_snapshot(recs).items() for e in errs]
        for rid, b in recs.items():
            if rid.startswith("media:") and b.get("blob_hash") and not cas.exists(b["blob_hash"]):
                found.append(f"{rid}: media bytes missing from CAS ({b['blob_hash'][:12]}…)")
        if found:
            problems[name] = found
    r = Result(code=EXIT_ERROR if problems else 0, data={"checked": revs, "problems": problems})
    for name in revs:
        r.say(f"{'FAIL' if name in problems else 'ok  '} {name}")
        for p in problems.get(name, []):
            r.say(f"     {p}")
    return r


# --- refs ----------------------------------------------------------------------------


@op(
    "branch",
    "create a branch (a production or production version)",
    Arg("name", positional=True),
    Arg("start", positional=True),
    Arg("run_type"),
    writes=True,
)
def op_branch(ctx: Context, *, name, start, run_type) -> Result:
    cid = ctx.repo().branch(ctx.who(), name, start, run_type=run_type)
    return Result(data={"ref": name, "commit": cid}, out=[cid])


@op(
    "tag",
    "create an immutable tag (an issue or release pin)",
    Arg("name", positional=True),
    Arg("target", positional=True),
    writes=True,
)
def op_tag(ctx: Context, *, name, target) -> Result:
    cid = ctx.repo().tag(ctx.who(), name, target)
    return Result(data={"ref": name, "commit": cid}, out=[cid])


@op(
    "reset",
    "move a branch to any commit (requires promote)",
    Arg("name", positional=True),
    Arg("target", positional=True),
    writes=True,
)
def op_reset(ctx: Context, *, name, target) -> Result:
    cid = ctx.repo().reset(ctx.who(), name, target)
    return Result(data={"ref": name, "commit": cid}, out=[cid])


@op(
    "archive",
    "hide (or --undo) a ref",
    Arg("name", positional=True),
    Arg("undo", switch=True),
    writes=True,
)
def op_archive(ctx: Context, *, name, undo) -> Result:
    ctx.repo().set_ref_status(ctx.who(), name, "active" if undo else "archived")
    return Result(data={"ref": name, "status": "active" if undo else "archived"})


@op(
    "delete-ref",
    "delete a ref (requires promote; its commits stay until gc)",
    Arg("name", positional=True),
    writes=True,
)
def op_delete_ref(ctx: Context, *, name) -> Result:
    ctx.repo().delete_ref(ctx.who(), name)
    return Result(data={"ref": name, "deleted": True})


# --- hand edits ----------------------------------------------------------------------


@op(
    "edit",
    "hand edit a branch as one human commit (what the IDE does)",
    Arg("branch", positional=True),
    Arg(
        "set",
        many=True,
        nargs=3,
        metavar=("RECORD", "POINTER", "JSON"),
        help="set one aspect: RECORD /json/pointer JSON (or @file.json)",
    ),
    Arg(
        "put",
        many=True,
        nargs=2,
        metavar=("RECORD", "JSON"),
        help="create or replace a whole record",
    ),
    Arg("delete", many=True, metavar="RECORD", help="delete a record"),
    Arg(
        "derived_from",
        many=True,
        metavar="RECORD",
        help="records the written records derive from (staleness)",
    ),
    Arg("message", flag="-m", default=""),
    writes=True,
)
def op_edit(ctx: Context, *, branch, set, put, delete, derived_from, message) -> Result:
    if not (set or put or delete):
        raise UsageError("edit: nothing to do (give --set, --put or --delete)")
    repo = ctx.repo()
    w = repo.begin_work(ctx.who(), target_ref=branch, author_kind="human")
    try:
        for rid, body in put:
            value = parse_json_value(body)
            if not isinstance(value, dict):
                raise UsageError(f"--put {rid}: body must be a JSON object")
            w.put(rid, value, derived_from=derived_from or None)
        for rid, ptr, value in set:
            w.patch(rid, ptr, parse_json_value(value), derived_from=derived_from or None)
        for rid in delete:
            w.delete(rid)
        cid = w.commit(message=message)
    except BaseException:
        w.abandon()
        raise
    info = repo.commit_info(cid)
    return Result(data={"commit": cid, "changes": sorted(info["changes"])}, out=[cid])


@op(
    "media-add",
    "add or replace a reference image (bytes to CAS, a media record in the branch)",
    Arg("branch", positional=True),
    Arg("record_id", positional=True, help="media:<id>"),
    Arg("file", positional=True),
    Arg("mime"),
    Arg("role", default="reference"),
    Arg("subject", help="record the image is a reference for"),
    Arg("message", flag="-m", default=""),
    writes=True,
)
def op_media_add(ctx: Context, *, branch, record_id, file, mime, role, subject, message) -> Result:
    if not record_id.startswith("media:"):
        raise UsageError("media-add: record id must start with 'media:'")
    data = Path(file).read_bytes()
    mime = mime or mimetypes.guess_type(file)[0] or "application/octet-stream"
    repo = ctx.repo()
    fields: dict[str, Any] = {"role": role, "filename": Path(file).name}
    if subject:
        fields["subject"] = subject
    body = repo.media_body(data, mime=mime, **fields)
    w = repo.begin_work(ctx.who(), target_ref=branch, author_kind="human")
    try:
        w.put(record_id, body, derived_from=[subject] if subject else None)
        cid = w.commit(message=message or f"media {record_id}")
    except BaseException:
        w.abandon()
        raise
    return Result(
        data={"commit": cid, "blob_hash": body["blob_hash"], "bytes": len(data)}, out=[cid]
    )


# --- promotion / staging -------------------------------------------------------------


def _conflict_lines(st: Any, r: Result) -> None:
    for c in st.conflicts():
        r.say(f"CONFLICT {c['record_id']} {c['aspect'] or '(whole record)'}")
        r.say(f"   ours:   {json.dumps(c['ours'], default=str)[:160]}")
        r.say(f"   theirs: {json.dumps(c['theirs'], default=str)[:160]}")


def _finish(st: Any, *, resolve: str | None, message: str) -> Result:
    if st.conflicts():
        if resolve:
            for c in st.conflicts():
                st.resolve(c["record_id"], c["aspect"], resolve)
        else:
            r = Result(
                code=EXIT_CONFLICT,
                data={
                    "staging": st.staging_id,
                    "conflicts": [
                        {
                            "record_id": c["record_id"],
                            "aspect": c["aspect"],
                            "ours": c["ours"],
                            "theirs": c["theirs"],
                        }
                        for c in st.conflicts()
                    ],
                },
            )
            _conflict_lines(st, r)
            r.note(
                f"staging {st.staging_id} left open: resolve with staging-resolve, "
                "then staging-commit"
            )
            return r
    problems = st.validate()
    if problems:
        r = Result(code=EXIT_ERROR, data={"staging": st.staging_id, "validation": problems})
        r.say(_j(r.data))
        r.note("staging left open: fix by staging more records or unstaging")
        return r
    cid = st.commit(message=message or "")
    return Result(data={"commit": cid, "staging": st.staging_id}, out=[cid])


@op(
    "promote",
    "cherry-pick / merge / revert into a branch (one validated commit) (VC-02..VC-09)",
    Arg("target", positional=True),
    Arg("source", flag="--from", help="commit or ref"),
    Arg("record"),
    Arg("aspect", help="JSON pointer, e.g. /facets/enclosure"),
    Arg("merge", switch=True, help="merge everything reachable from --from"),
    Arg("revert", switch=True, help="stage the inverse of --from"),
    Arg("resolve", choices=("ours", "theirs"), help="resolve every conflict this way"),
    Arg("message", flag="-m", default=""),
    writes=True,
)
def op_promote(
    ctx: Context, *, target, source, record, aspect, merge, revert, resolve, message
) -> Result:
    if not source:
        raise UsageError("promote: --from is required")
    if aspect and not record:
        raise UsageError("promote: --aspect needs --record")
    st = ctx.repo().open_staging(ctx.who(), target, message=message or "")
    if merge:
        n = st.stage_merge(source)
    elif revert:
        n = st.stage_revert(source, record)
    elif aspect:
        n = st.stage_aspect(source, record, aspect)
    elif record:
        n = st.stage_record(source, record)
    else:
        n = st.stage_commit(source)
    r = _finish(st, resolve=resolve, message=message)
    r.err.insert(0, f"staged {n} change(s) in {st.staging_id}")
    return r


@op("staging-show", "list staged rows", Arg("staging_id", positional=True))
def op_staging_show(ctx: Context, *, staging_id) -> Result:
    rows = ctx.repo().resume_staging(ctx.who(), staging_id).staged()
    r = Result(data=rows)
    for row in rows:
        r.say(
            f"{row['state']:<9} {row['record_id']} {row['aspect'] or '(whole record)'}  "
            f"from {row['source_commit']}"
        )
    return r


@op(
    "staging-resolve",
    "resolve one conflict: ours|theirs|base|delete|json:<value>",
    Arg("staging_id", positional=True),
    Arg("record_id", positional=True),
    Arg("aspect", positional=True, help="JSON pointer, or '' for the whole record"),
    Arg("choice", positional=True),
    writes=True,
)
def op_staging_resolve(ctx: Context, *, staging_id, record_id, aspect, choice) -> Result:
    value: Any = choice
    if choice.startswith("json:"):
        value = {"value": parse_json_value(choice[5:])}
    elif choice == "delete":
        value = {"delete": True}
    st = ctx.repo().resume_staging(ctx.who(), staging_id)
    st.resolve(record_id, aspect, value)
    return Result(data={"staging": staging_id, "remaining": len(st.conflicts())})


@op(
    "staging-commit",
    "validate and commit an open staging area",
    Arg("staging_id", positional=True),
    Arg("message", flag="-m", default=""),
    writes=True,
)
def op_staging_commit(ctx: Context, *, staging_id, message) -> Result:
    return _finish(ctx.repo().resume_staging(ctx.who(), staging_id), resolve=None, message=message)


@op("staging-abandon", "abandon a staging area", Arg("staging_id", positional=True), writes=True)
def op_staging_abandon(ctx: Context, *, staging_id) -> Result:
    ctx.repo().resume_staging(ctx.who(), staging_id).abandon()
    return Result(data={"staging": staging_id, "status": "abandoned"})


# --- drop / undrop / gc ----------------------------------------------------------------


@op(
    "drop",
    "delete a commit from history (requires promote) (VC-15)",
    Arg("commit", positional=True),
    Arg("mode", choices=("abort", "cascade", "orphan"), default="abort"),
    Arg("force_tags", switch=True),
    writes=True,
)
def op_drop(ctx: Context, *, commit, mode, force_tags) -> Result:
    return _emit(ctx.repo().drop_commit(ctx.who(), commit, mode=mode, force_tags=force_tags))


@op("undrop", "restore refs from before a drop", Arg("drop_id", positional=True), writes=True)
def op_undrop(ctx: Context, *, drop_id) -> Result:
    return _emit(ctx.repo().undrop(ctx.who(), drop_id))


@op(
    "gc",
    "collect dropped commits past the grace period (requires promote)",
    Arg("grace_days", type=float, default=7.0),
    Arg("purge_media", switch=True),
    Arg("now", help="ISO time to treat as now (audits, tests)"),
    writes=True,
)
def op_gc(ctx: Context, *, grace_days, purge_media, now) -> Result:
    return _emit(ctx.repo().gc(ctx.who(), grace_days=grace_days, purge_media=purge_media, now=now))


# --- projections and artifacts ---------------------------------------------------------


@op(
    "checkout",
    "project a ref into the legacy tables (older consumers)",
    Arg("rev", positional=True),
    writes=True,
)
def op_checkout(ctx: Context, *, rev) -> Result:
    return _emit(checkout(ctx.repo(), rev))


def _export_records(repo: Any, rev: str) -> dict[str, Any]:
    recs = repo.records(rev)
    for b in recs.values():
        if isinstance(b.get("text"), str):  # sources: keep metadata, not the full text
            b["text"] = f"<{len(b['text'])} chars in CMS>"
    return recs


@op(
    "export",
    "story-record/v1 JSON (source texts summarized)",
    Arg("rev", positional=True),
    Arg("out"),
)
def op_export(ctx: Context, *, rev, out) -> Result:
    repo = ctx.repo()
    doc = {
        "format": "story-record/v1",
        "commit": repo.resolve(rev),
        "rev": rev,
        "records": _export_records(repo, rev),
    }
    r = Result(data=doc)
    _write_out(out, json.dumps(doc, indent=1, ensure_ascii=False) + "\n", r)
    return r

