"""FOLK asset-generation one-offs — CurioShelf tool contracts the pipeline calls.

Pass ``dry_run=True`` to validate and return the planned command without invoking
Comfy or scripts. Pass ``backend=mock`` (or configure ``folk_runtime``) to exercise
functional action paths with in-process Comfy/script/judge doubles — MechaHarness-style.
Judges/completers use OpenAI via ``reason_client`` when ``backend=live``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from curioshelf.cms.spec import EXIT_ERROR, EXIT_OK, Arg, Result
from curioshelf.tools import folk_runtime as fr
from curioshelf.tools.folk_host import (
    default_comfy_url,
    ensure_tools_path,
    resolve_repo_root,
)
from curioshelf.tools.registry import tool

_BACKEND = Arg(
    "backend",
    default="live",
    choices=("live", "mock"),
    help="live = real Comfy/scripts/OpenAI; mock = injectable doubles (CI)",
)


def _repo(repo_root: str | None) -> Path:
    return resolve_repo_root(repo_root)


def _finish(script_result: dict[str, Any], *, extra: dict[str, Any] | None = None) -> Result:
    data = {**(extra or {}), **script_result}
    code = int(script_result.get("code") or 0)
    out = [ln for ln in (script_result.get("stdout") or "").splitlines() if ln]
    err = [ln for ln in (script_result.get("stderr") or "").splitlines() if ln]
    if code != 0:
        return Result(
            code=EXIT_ERROR if code != 2 else 2,
            data=data,
            out=out,
            err=err or [f"exit {code}"],
        )
    return Result(code=EXIT_OK, data=data, out=out, err=err)


def _from_action(payload: dict[str, Any], *, ok_lines: list[str] | None = None) -> Result:
    code = int(payload.get("code") if payload.get("code") is not None else (0 if payload.get("ok") else EXIT_ERROR))
    err = []
    if not payload.get("ok", code == 0):
        err = [payload.get("error") or f"exit {code}"]
    return Result(
        code=EXIT_OK if code == 0 and payload.get("ok", True) else (2 if code == 2 else EXIT_ERROR),
        data=payload,
        out=ok_lines or ([f"ok {payload.get('slug', '')}".strip()] if code == 0 else []),
        err=[e for e in err if e],
    )


def _dry(name: str, argv: list[str], repo: Path, rel: str, **extra: Any) -> Result:
    cmd = ["python", str(repo / rel), *argv]
    return Result(
        data={
            "dry_run": True,
            "tool": name,
            "repo_root": str(repo),
            "script": rel,
            "argv": argv,
            "cmd": cmd,
            **extra,
        },
        out=[f"dry_run: {' '.join(cmd)}"],
    )


@tool(
    "folk.comfy.health",
    "check ComfyUI reachability for FOLK image generation",
    Arg("comfy_url", help="Comfy base URL (default MECHA_COMFY_BASE_URL)"),
    Arg("repo_root", help="FOLK repo root (for importing tools/pencil_pass)"),
    Arg("dry_run", switch=True, help="skip network; return planned URL"),
    _BACKEND,
    group="folk",
)
def folk_comfy_health(
    *,
    comfy_url: str | None,
    repo_root: str | None,
    dry_run: bool,
    backend: str,
) -> Result:
    url = default_comfy_url(comfy_url)
    if dry_run:
        return Result(
            data={"dry_run": True, "url": url, "ok": None, "backend": backend},
            out=[f"would probe {url}"],
        )
    try:
        repo = _repo(repo_root)
        ensure_tools_path(repo)
        client = fr.get_comfy(url, backend=backend)
        ok = bool(client.healthy())
        return Result(
            code=EXIT_OK if ok else EXIT_ERROR,
            data={
                "url": url,
                "ok": ok,
                "repo_root": str(repo),
                "backend": fr.effective_backend(backend),
            },
            out=[f"comfy {'ok' if ok else 'unreachable'}: {url}"],
            err=[] if ok else [f"ComfyUI not reachable at {url}"],
        )
    except Exception as exc:  # noqa: BLE001
        return Result(
            code=EXIT_ERROR,
            data={"url": url, "ok": False, "error": str(exc), "backend": backend},
            err=[str(exc)],
        )


@tool(
    "folk.concept.emit_dag",
    "emit concept DAG prompts + manifest for a character or prop slug",
    Arg("slug", help="character/prop slug under production/character-refs/"),
    Arg("track", default="people", choices=("people", "object")),
    Arg("force", switch=True),
    Arg("repo_root", help="FOLK repo root"),
    Arg("dry_run", switch=True),
    _BACKEND,
    group="folk",
)
def folk_concept_emit_dag(
    *,
    slug: str | None,
    track: str,
    force: bool,
    repo_root: str | None,
    dry_run: bool,
    backend: str,
) -> Result:
    if not slug:
        return Result(code=2, data={"kind": "usage"}, err=["slug required"])
    repo = _repo(repo_root)
    rel = "tools/emit_concept_dag.py"
    argv = ["--slug", slug, "--track", track]
    if force:
        argv.append("--force")
    expected = repo / "production" / "character-refs" / slug / "manifest.json"
    if dry_run:
        return _dry(
            "folk.concept.emit_dag",
            argv,
            repo,
            rel,
            slug=slug,
            track=track,
            expected=str(expected),
            backend=backend,
        )
    stub = [expected] if fr.effective_backend(backend) == "mock" else None
    return _finish(
        fr.invoke_script(repo, rel, argv, backend=backend, stub_files=stub),
        extra={"slug": slug, "track": track, "backend": fr.effective_backend(backend)},
    )


@tool(
    "folk.concept.lock_generate",
    "generate concept lock T2I candidates into concept/lock/rounds/rNN/",
    Arg("slug"),
    Arg("round", default="r01"),
    Arg("candidates", type=int, default=3),
    Arg("track", default="people", choices=("people", "object")),
    Arg("comfy_url"),
    Arg("load_media", switch=True),
    Arg("repo_root"),
    Arg("dry_run", switch=True),
    _BACKEND,
    group="folk",
)
def folk_concept_lock_generate(
    *,
    slug: str | None,
    round: str,
    candidates: int,
    track: str,
    comfy_url: str | None,
    load_media: bool,
    repo_root: str | None,
    dry_run: bool,
    backend: str,
) -> Result:
    if not slug:
        return Result(code=2, data={"kind": "usage"}, err=["slug required"])
    repo = _repo(repo_root)
    rel = "tools/run_concept_lock.py"
    argv = [
        "--slug",
        slug,
        "--round",
        round,
        "--candidates",
        str(candidates),
        "--track",
        track,
        "--comfy",
        default_comfy_url(comfy_url),
    ]
    if load_media:
        argv.append("--load-media")
    out_hint = (
        repo
        / "production"
        / "character-refs"
        / slug
        / "concept"
        / "lock"
        / "rounds"
        / round
    )
    if dry_run:
        return _dry(
            "folk.concept.lock_generate",
            argv,
            repo,
            rel,
            slug=slug,
            output_dir=str(out_hint),
            backend=backend,
        )
    # Functional action path (live Comfy or mock) — covers inference without argv-only wrap.
    return _from_action(
        fr.action_lock_generate(
            repo,
            slug=slug,
            round=round,
            candidates=candidates,
            track=track,
            comfy_url=comfy_url,
            backend=backend,
        ),
        ok_lines=[f"wrote candidates under {out_hint}"],
    )


@tool(
    "folk.concept.lock_approve",
    "promote a lock candidate to current.png + APPROVED (optional c23s bridge)",
    Arg("slug"),
    Arg("source", help="path under concept/lock/ or absolute PNG"),
    Arg("bridge", switch=True, help="ingest APPROVED lock into c23s"),
    Arg("repo_root"),
    Arg("dry_run", switch=True),
    _BACKEND,
    group="folk",
)
def folk_concept_lock_approve(
    *,
    slug: str | None,
    source: str | None,
    bridge: bool,
    repo_root: str | None,
    dry_run: bool,
    backend: str,
) -> Result:
    if not slug or not source:
        return Result(code=2, data={"kind": "usage"}, err=["slug and source required"])
    repo = _repo(repo_root)
    rel = "tools/approve_concept_lock.py"
    argv = ["--slug", slug, "--from", source]
    if bridge:
        argv.append("--bridge")
    if dry_run:
        return _dry(
            "folk.concept.lock_approve",
            argv,
            repo,
            rel,
            slug=slug,
            source=source,
            bridge=bridge,
            backend=backend,
        )
    return _from_action(
        fr.action_lock_approve(repo, slug=slug, source=source, bridge=bridge),
        ok_lines=[f"approved {slug}"],
    )


@tool(
    "folk.concept.dag_run",
    "run next concept DAG wave (orthos/emotions/walk) for an APPROVED lock",
    Arg("slug"),
    Arg("limit", type=int, default=0, help="max jobs (0 = all ready)"),
    Arg("comfy_url"),
    Arg("load_media", switch=True),
    Arg("dry_run", switch=True, help="pass --dry-run to FOLK script when supported, else plan only"),
    Arg("repo_root"),
    _BACKEND,
    group="folk",
)
def folk_concept_dag_run(
    *,
    slug: str | None,
    limit: int,
    comfy_url: str | None,
    load_media: bool,
    dry_run: bool,
    repo_root: str | None,
    backend: str,
) -> Result:
    if not slug:
        return Result(code=2, data={"kind": "usage"}, err=["slug required"])
    repo = _repo(repo_root)
    rel = "tools/run_concept_dag.py"
    argv = ["--slug", slug, "--comfy", default_comfy_url(comfy_url)]
    if limit and limit > 0:
        argv.extend(["--limit", str(limit)])
    if load_media:
        argv.append("--load-media")
    if dry_run:
        return _dry(
            "folk.concept.dag_run",
            argv + ["--dry-run"],
            repo,
            rel,
            slug=slug,
            backend=backend,
        )
    stub_dir = (
        repo
        / "production"
        / "character-refs"
        / slug
        / "concept"
        / "dag"
        / "mock-wave.json"
    )
    stub = [stub_dir] if fr.effective_backend(backend) == "mock" else None
    return _finish(
        fr.invoke_script(repo, rel, argv, backend=backend, stub_files=stub),
        extra={"slug": slug, "backend": fr.effective_backend(backend)},
    )


@tool(
    "folk.setting.lock_emit",
    "emit setting lock bible + optional plate generation for one slug",
    Arg("slug"),
    Arg("title"),
    Arg("write", type=bool, default=True, help="write bible.json (default true)"),
    Arg("approve", switch=True),
    Arg("load_media", switch=True),
    Arg("comfy_url"),
    Arg("repo_root"),
    Arg("dry_run", switch=True),
    _BACKEND,
    group="folk",
)
def folk_setting_lock_emit(
    *,
    slug: str | None,
    title: str | None,
    write: bool,
    approve: bool,
    load_media: bool,
    comfy_url: str | None,
    repo_root: str | None,
    dry_run: bool,
    backend: str,
) -> Result:
    if not slug:
        return Result(code=2, data={"kind": "usage"}, err=["slug required"])
    repo = _repo(repo_root)
    rel = "tools/comic_multipass/emit_setting_lock.py"
    url = default_comfy_url(comfy_url)
    argv = ["--slug", slug, "--comfy", url]
    if title:
        argv.extend(["--title", title])
    if write:
        argv.append("--write")
    if approve:
        argv.append("--approve")
    if load_media:
        argv.append("--load-media")
    expected = repo / "production" / "comic" / "settings" / slug / "bible.json"
    if dry_run:
        return _dry(
            "folk.setting.lock_emit",
            argv,
            repo,
            rel,
            slug=slug,
            comfy_url=url,
            expected=str(expected),
            backend=backend,
        )
    stub = [expected] if fr.effective_backend(backend) == "mock" else None
    return _finish(
        fr.invoke_script(repo, rel, argv, backend=backend, stub_files=stub),
        extra={"slug": slug, "backend": fr.effective_backend(backend)},
    )


@tool(
    "folk.previs.emit_text",
    "emit pose-briefs.json + panel-script.json for previs (one scene or all)",
    Arg("scene", type=int, default=0, help="scene number; 0 = all"),
    Arg("repo_root"),
    Arg("dry_run", switch=True),
    _BACKEND,
    group="folk",
)
def folk_previs_emit_text(
    *, scene: int, repo_root: str | None, dry_run: bool, backend: str
) -> Result:
    repo = _repo(repo_root)
    rel = "tools/emit_previs_text.py"
    argv: list[str] = []
    if scene and scene > 0:
        argv.extend(["--scene", str(scene)])
    stub_paths: list[Path] = []
    if scene and scene > 0:
        scene_dir = repo / "production" / "comic" / "previs" / f"scene-{scene:02d}"
        stub_paths = [
            scene_dir / "pose-briefs.json",
            scene_dir / "panel-script.json",
        ]
    if dry_run:
        return _dry(
            "folk.previs.emit_text",
            argv,
            repo,
            rel,
            scene=scene or None,
            backend=backend,
        )
    stub = stub_paths if fr.effective_backend(backend) == "mock" else None
    return _finish(
        fr.invoke_script(repo, rel, argv, backend=backend, stub_files=stub),
        extra={"scene": scene or None, "backend": fr.effective_backend(backend)},
    )


@tool(
    "folk.previs.scene_render",
    "render previs pose plates and/or panels for one scene via Comfy",
    Arg("scene", type=int, help="scene number"),
    Arg("comfy_url"),
    Arg("poses_only", switch=True),
    Arg("panels_only", switch=True),
    Arg("limit_poses", type=int, default=0),
    Arg("limit_panels", type=int, default=0),
    Arg("load_media", switch=True),
    Arg("repo_root"),
    Arg("dry_run", switch=True),
    _BACKEND,
    group="folk",
)
def folk_previs_scene_render(
    *,
    scene: int | None,
    comfy_url: str | None,
    poses_only: bool,
    panels_only: bool,
    limit_poses: int,
    limit_panels: int,
    load_media: bool,
    repo_root: str | None,
    dry_run: bool,
    backend: str,
) -> Result:
    if not scene:
        return Result(code=2, data={"kind": "usage"}, err=["scene required"])
    repo = _repo(repo_root)
    rel = "tools/run_previs_scene.py"
    argv = ["--scene", str(scene), "--comfy", default_comfy_url(comfy_url)]
    if poses_only:
        argv.append("--poses-only")
    if panels_only:
        argv.append("--panels-only")
    if limit_poses and limit_poses > 0:
        argv.extend(["--limit-poses", str(limit_poses)])
    if limit_panels and limit_panels > 0:
        argv.extend(["--limit-panels", str(limit_panels)])
    if load_media:
        argv.append("--load-media")
    if dry_run:
        return _dry(
            "folk.previs.scene_render",
            argv,
            repo,
            rel,
            scene=scene,
            backend=backend,
        )
    stub = None
    if fr.effective_backend(backend) == "mock":
        out = repo / "production" / "comic" / "previs" / f"scene-{int(scene):02d}" / "poses"
        stub = [out / "pose-01.png"]
    return _finish(
        fr.invoke_script(repo, rel, argv, backend=backend, stub_files=stub),
        extra={"scene": scene, "backend": fr.effective_backend(backend)},
    )


@tool(
    "folk.comic.issue_images",
    "render comic panel images for a run (capped one-off)",
    Arg("run", help="run id, path, or 'latest'"),
    Arg("comfy_url"),
    Arg("max_panels", type=int, default=0),
    Arg("pages", help="comma-separated page numbers"),
    Arg("recipe"),
    Arg("load_media", switch=True),
    Arg("repo_root"),
    Arg("dry_run", switch=True),
    _BACKEND,
    group="folk",
)
def folk_comic_issue_images(
    *,
    run: str | None,
    comfy_url: str | None,
    max_panels: int,
    pages: str | None,
    recipe: str | None,
    load_media: bool,
    repo_root: str | None,
    dry_run: bool,
    backend: str,
) -> Result:
    if not run:
        return Result(code=2, data={"kind": "usage"}, err=["run required"])
    repo = _repo(repo_root)
    rel = "tools/comic_multipass/run_issue_images.py"
    argv = ["--run", run, "--comfy", default_comfy_url(comfy_url)]
    if max_panels and max_panels > 0:
        argv.extend(["--max-panels", str(max_panels)])
    if pages:
        argv.extend(["--pages", pages])
    if recipe:
        argv.extend(["--recipe", recipe])
    if load_media:
        argv.append("--load-media")
    if dry_run:
        return _dry(
            "folk.comic.issue_images",
            argv,
            repo,
            rel,
            run=run,
            backend=backend,
        )
    stub = None
    if fr.effective_backend(backend) == "mock":
        stub = [
            repo
            / "production"
            / "comic"
            / "runs"
            / str(run)
            / "panels"
            / "panel-0001.png"
        ]
    return _finish(
        fr.invoke_script(repo, rel, argv, backend=backend, stub_files=stub),
        extra={"run": run, "backend": fr.effective_backend(backend)},
    )


@tool(
    "folk.inference.judge",
    "judge checklist / plate QA via OpenAI (live) or MockJudge (mock)",
    Arg("user", help="judge user prompt (checklist)"),
    Arg("system", help="optional system prompt"),
    Arg("image_path", help="optional image path for vision QA"),
    Arg("max_tokens", type=int, default=4096),
    Arg("temperature", type=float, default=0.1),
    Arg("repo_root", help="FOLK repo root (tools/ on path for live)"),
    Arg("dry_run", switch=True),
    _BACKEND,
    group="folk",
)
def folk_inference_judge(
    *,
    user: str | None,
    system: str | None,
    image_path: str | None,
    max_tokens: int,
    temperature: float,
    repo_root: str | None,
    dry_run: bool,
    backend: str,
) -> Result:
    if not user:
        return Result(code=2, data={"kind": "usage"}, err=["user required"])
    be = fr.effective_backend(backend)
    if dry_run:
        return Result(
            data={
                "dry_run": True,
                "tool": "folk.inference.judge",
                "backend": be,
                "source": "openai" if be == "live" else "mock",
                "user_chars": len(user),
                "image_path": image_path,
            },
            out=[f"would judge via {be} ({'openai' if be == 'live' else 'mock'})"],
        )
    repo = _repo(repo_root) if repo_root or be == "live" else None
    if repo is not None and be == "live":
        ensure_tools_path(repo)
    payload = fr.action_judge(
        user=user,
        system=system or "",
        image_path=image_path,
        max_tokens=max_tokens,
        temperature=temperature,
        repo_root=repo,
        backend=backend,
    )
    return _from_action(
        payload,
        ok_lines=[f"judge {payload.get('source', be)} chars={len(payload.get('text') or '')}"],
    )


@tool(
    "folk.inference.complete",
    "text completion via OpenAI (live) or MockCompleter (mock)",
    Arg("user", help="user prompt"),
    Arg("system", help="optional system prompt"),
    Arg("max_tokens", type=int, default=4096),
    Arg("temperature", type=float, default=0.3),
    Arg("json_mode", switch=True),
    Arg("repo_root", help="FOLK repo root (tools/ on path for live)"),
    Arg("dry_run", switch=True),
    _BACKEND,
    group="folk",
)
def folk_inference_complete(
    *,
    user: str | None,
    system: str | None,
    max_tokens: int,
    temperature: float,
    json_mode: bool,
    repo_root: str | None,
    dry_run: bool,
    backend: str,
) -> Result:
    if not user:
        return Result(code=2, data={"kind": "usage"}, err=["user required"])
    be = fr.effective_backend(backend)
    if dry_run:
        return Result(
            data={
                "dry_run": True,
                "tool": "folk.inference.complete",
                "backend": be,
                "source": "openai" if be == "live" else "mock",
                "user_chars": len(user),
                "json_mode": json_mode,
            },
            out=[f"would complete via {be} ({'openai' if be == 'live' else 'mock'})"],
        )
    repo = _repo(repo_root) if repo_root or be == "live" else None
    if repo is not None and be == "live":
        ensure_tools_path(repo)
    payload = fr.action_complete(
        user=user,
        system=system or "",
        max_tokens=max_tokens,
        temperature=temperature,
        json_mode=json_mode,
        repo_root=repo,
        backend=backend,
    )
    return _from_action(
        payload,
        ok_lines=[f"complete {payload.get('source', be)} chars={len(payload.get('text') or '')}"],
    )

