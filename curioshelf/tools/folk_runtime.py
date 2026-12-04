"""Injectable FOLK generation runtime — live Comfy/scripts or in-process mocks.

Mirrors MechaHarness ``backend=mock``: acceptance tests bind doubles here so
``folk.*`` tools exercise functional action paths without network inference.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from curioshelf.tools.folk_host import default_comfy_url, ensure_tools_path, run_script

# Minimal 1×1 PNG (valid bytes for lock candidates / approve copies).
PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)


class ComfyPort(Protocol):
    def healthy(self) -> bool: ...

    def submit(self, workflow: dict[str, Any]) -> str: ...

    def wait(self, prompt_id: str, poll: float = 1.5, deadline_s: float = 600.0) -> dict: ...

    def fetch(self, filename: str, subfolder: str = "", type_: str = "output") -> bytes: ...

    def first_image(self, history: dict) -> tuple[str, str, str]: ...


class MockComfyClient:
    """In-process Comfy double — no network (MechaHarness mock analogue)."""

    def __init__(self, base_url: str = "mock://comfy", reachable: bool = True) -> None:
        self.base_url = base_url.rstrip("/")
        self._reachable = reachable
        self.submitted: list[dict[str, Any]] = []
        self._n = 0

    def healthy(self) -> bool:
        return bool(self._reachable)

    def submit(self, workflow: dict[str, Any]) -> str:
        self._n += 1
        self.submitted.append(workflow)
        return f"mock-prompt-{self._n}"

    def wait(self, prompt_id: str, poll: float = 1.5, deadline_s: float = 600.0) -> dict:
        return {
            "outputs": {
                "1": {
                    "images": [
                        {
                            "filename": f"{prompt_id}.png",
                            "subfolder": "",
                            "type": "output",
                        }
                    ]
                }
            }
        }

    def fetch(self, filename: str, subfolder: str = "", type_: str = "output") -> bytes:
        return PNG_1X1

    def first_image(self, history: dict) -> tuple[str, str, str]:
        outputs = history.get("outputs") or {}
        for node_out in outputs.values():
            images = node_out.get("images") or []
            if images:
                img = images[0]
                return img["filename"], img.get("subfolder", ""), img.get("type", "output")
        raise RuntimeError("mock history has no images")


class JudgePort(Protocol):
    def __call__(
        self,
        user: str,
        *,
        system: str = "",
        image_path: Path | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.1,
    ) -> str: ...


class CompleterPort(Protocol):
    def __call__(
        self,
        user: str,
        *,
        system: str = "",
        max_tokens: int = 4096,
        temperature: float = 0.3,
        json_mode: bool = False,
        response_format: dict | None = None,
        json_schema: dict | None = None,
    ) -> str: ...


_MOCK_JUDGE_FALLBACK = json.dumps(
    {
        "results": [{"id": "q1", "pass": True, "notes": "mock pass"}],
        "summary": "ok",
        "source": "mock-judge",
    }
)


class MockJudge:
    """In-process judge double — canned checklist JSON (no OpenAI/network)."""

    def __init__(self, response: str | None = None) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self,
        user: str,
        *,
        system: str = "",
        image_path: Path | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.1,
    ) -> str:
        import re

        self.calls.append(
            {
                "user": user[:200],
                "system": system[:80],
                "image_path": str(image_path) if image_path else None,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
        )
        if self.response is not None:
            return self.response
        ids = re.findall(r"^-\s+(\S+):", user, flags=re.M)
        if not ids:
            return _MOCK_JUDGE_FALLBACK
        return json.dumps(
            {
                "results": [{"id": i, "pass": True, "notes": "mock-judge pass"} for i in ids],
                "summary": "ok",
                "source": "mock-judge",
            }
        )


class MockCompleter:
    """In-process text completer double for CI."""

    def __init__(self, response: str = '{"ok": true, "source": "mock-completer"}') -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self,
        user: str,
        *,
        system: str = "",
        max_tokens: int = 4096,
        temperature: float = 0.3,
        json_mode: bool = False,
        response_format: dict | None = None,
        json_schema: dict | None = None,
    ) -> str:
        self.calls.append(
            {
                "user": user[:200],
                "system": system[:80],
                "max_tokens": max_tokens,
                "json_mode": json_mode,
            }
        )
        return self.response


ScriptRunner = Callable[..., dict[str, Any]]
ComfyFactory = Callable[[str], ComfyPort]
JudgeFactory = Callable[[], JudgePort]
CompleterFactory = Callable[[], CompleterPort]


@dataclass
class FolkRuntime:
    """Process-wide doubles for FOLK tool execution."""

    backend: str = "live"  # live | mock
    comfy_factory: ComfyFactory | None = None
    script_runner: ScriptRunner | None = None
    judge_factory: JudgeFactory | None = None
    completer_factory: CompleterFactory | None = None
    log: list[str] = field(default_factory=list)


_RUNTIME = FolkRuntime()


def configure_runtime(
    *,
    backend: str | None = None,
    comfy_factory: ComfyFactory | None = None,
    script_runner: ScriptRunner | None = None,
    judge_factory: JudgeFactory | None = None,
    completer_factory: CompleterFactory | None = None,
) -> FolkRuntime:
    if backend is not None:
        _RUNTIME.backend = backend
    if comfy_factory is not None:
        _RUNTIME.comfy_factory = comfy_factory
    if script_runner is not None:
        _RUNTIME.script_runner = script_runner
    if judge_factory is not None:
        _RUNTIME.judge_factory = judge_factory
    if completer_factory is not None:
        _RUNTIME.completer_factory = completer_factory
    return _RUNTIME


def reset_runtime() -> None:
    _RUNTIME.backend = "live"
    _RUNTIME.comfy_factory = None
    _RUNTIME.script_runner = None
    _RUNTIME.judge_factory = None
    _RUNTIME.completer_factory = None
    _RUNTIME.log.clear()


def runtime() -> FolkRuntime:
    return _RUNTIME


def effective_backend(backend: str | None = None) -> str:
    return (backend or _RUNTIME.backend or "live").lower()


def get_comfy(url: str | None = None, *, backend: str | None = None) -> ComfyPort:
    base = default_comfy_url(url)
    be = effective_backend(backend)
    if _RUNTIME.comfy_factory is not None:
        return _RUNTIME.comfy_factory(base)
    if be == "mock":
        return MockComfyClient(base_url=base)
    # live — import FOLK ComfyClient
    # repo path may not be set; caller should ensure_tools_path first when needed
    from pencil_pass.comfy_qwen import ComfyClient  # type: ignore[import-not-found]

    return ComfyClient(base)


def invoke_script(
    repo_root: Path,
    rel: str,
    argv: list[str],
    *,
    timeout: float | None = None,
    backend: str | None = None,
    stub_files: list[Path] | None = None,
) -> dict[str, Any]:
    """Run FOLK script, or a mock runner that optionally writes stub files."""
    be = effective_backend(backend)
    if _RUNTIME.script_runner is not None:
        return _RUNTIME.script_runner(
            repo_root, rel, argv, timeout=timeout, backend=be
        )
    if be == "mock":
        for path in stub_files or []:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix.lower() == ".png":
                path.write_bytes(PNG_1X1)
            elif path.suffix.lower() == ".json":
                if not path.is_file():
                    path.write_text("{}\n", encoding="utf-8")
            else:
                path.write_text(f"mock:{rel}\n", encoding="utf-8")
        return {
            "cmd": ["mock", str(repo_root / rel), *argv],
            "code": 0,
            "stdout": f"mock ok {rel}\n",
            "stderr": "",
            "script": str(repo_root / rel),
            "repo_root": str(repo_root),
            "backend": "mock",
        }
    return run_script(repo_root, rel, argv, timeout=timeout)


def refs_slug_dir(repo: Path, slug: str) -> Path:
    return repo / "production" / "character-refs" / slug


def ensure_lock_prompt(repo: Path, slug: str, *, track: str = "people") -> Path:
    """Ensure a lock prompt JSON exists (scaffold for mock lock generate)."""
    base = refs_slug_dir(repo, slug)
    prompts = base / "concept" / "prompts"
    prompts.mkdir(parents=True, exist_ok=True)
    lock_prompt = prompts / f"{slug}__lock.json"
    if not lock_prompt.is_file():
        lock_prompt.write_text(
            json.dumps(
                {
                    "prompt": f"mock lock for {slug} ({track})",
                    "negative_prompt": "",
                    "width": 64,
                    "height": 64,
                    "steps": 1,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    man = base / "manifest.json"
    if not man.is_file():
        man.write_text(
            json.dumps({"slug": slug, "track": track, "lock_approved": False}, indent=2)
            + "\n",
            encoding="utf-8",
        )
    return lock_prompt


def action_lock_generate(
    repo: Path,
    *,
    slug: str,
    round: str = "r01",
    candidates: int = 1,
    track: str = "people",
    comfy_url: str | None = None,
    backend: str | None = None,
) -> dict[str, Any]:
    """Functional lock candidate generation via injectable ComfyPort."""
    ensure_tools_path(repo)
    lock_prompt = ensure_lock_prompt(repo, slug, track=track)
    meta = json.loads(lock_prompt.read_text(encoding="utf-8"))
    out_dir = refs_slug_dir(repo, slug) / "concept" / "lock" / "rounds" / round
    out_dir.mkdir(parents=True, exist_ok=True)

    client = get_comfy(comfy_url, backend=backend)
    if not client.healthy():
        return {
            "ok": False,
            "code": 2,
            "error": f"ComfyUI not reachable at {getattr(client, 'base_url', comfy_url)}",
            "output_dir": str(out_dir),
            "files": [],
        }

    files: list[str] = []
    for i in range(1, max(1, candidates) + 1):
        dest = out_dir / f"candidate-{i:02d}.png"
        # Prefer FOLK workflow builder when available; mock path tolerates empty wf.
        try:
            from pencil_pass.comfy_qwen import build_api_prompt  # type: ignore[import-not-found]

            wf = build_api_prompt(
                prompt=meta.get("prompt", ""),
                negative_prompt=meta.get("negative_prompt", ""),
                width=int(meta.get("width", 64)),
                height=int(meta.get("height", 64)),
                steps=int(meta.get("steps", 1)),
                filename_prefix=f"folk/{slug}/lock/{round}/c{i}",
            )
        except Exception:  # noqa: BLE001
            wf = {"mock": True, "prompt": meta.get("prompt", "")}
        pid = client.submit(wf)
        hist = client.wait(pid)
        fn, sub, typ = client.first_image(hist)
        dest.write_bytes(client.fetch(fn, sub, typ))
        files.append(str(dest))

    notes = out_dir / "NOTES.md"
    notes.write_text(f"# Round {round} — {slug}\n\nmock/live lock candidates\n", encoding="utf-8")
    return {
        "ok": True,
        "code": 0,
        "slug": slug,
        "output_dir": str(out_dir),
        "files": files,
        "backend": effective_backend(backend),
    }


def action_lock_approve(
    repo: Path,
    *,
    slug: str,
    source: str,
    bridge: bool = False,
) -> dict[str, Any]:
    """Promote a candidate to current.png + APPROVED (filesystem; bridge optional)."""
    base = refs_slug_dir(repo, slug) / "concept" / "lock"
    src = Path(source)
    if not src.is_file():
        src = base / source
    if not src.is_file():
        return {"ok": False, "code": 1, "error": f"missing source: {source}"}

    base.mkdir(parents=True, exist_ok=True)
    dest = base / "current.png"
    dest.write_bytes(src.read_bytes())
    meta = {
        "slug": slug,
        "source": str(source),
        "approved_at": "test",
    }
    approved = base / "APPROVED"
    approved.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    man = refs_slug_dir(repo, slug) / "manifest.json"
    if man.is_file():
        data = json.loads(man.read_text(encoding="utf-8"))
        data["lock_approved"] = True
        man.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    out = {
        "ok": True,
        "code": 0,
        "slug": slug,
        "current": str(dest),
        "approved": str(approved),
        "bridge": bridge,
    }
    if bridge:
        out["bridge_skipped"] = True
        out["bridge_note"] = "bridge ingest not invoked from unit mock path"
    return out

def get_judge(*, backend: str | None = None) -> JudgePort:
    """Return injectable judge; live backend uses OpenAI via reason_client.vlm_complete."""
    be = effective_backend(backend)
    if _RUNTIME.judge_factory is not None:
        return _RUNTIME.judge_factory()
    if be == "mock":
        return MockJudge()
    return _LiveOpenAIJudge()


def get_completer(*, backend: str | None = None) -> CompleterPort:
    """Return injectable completer; live backend uses OpenAI via reason_complete."""
    be = effective_backend(backend)
    if _RUNTIME.completer_factory is not None:
        return _RUNTIME.completer_factory()
    if be == "mock":
        return MockCompleter()
    return _LiveOpenAICompleter()


class _LiveOpenAIJudge:
    """Delegate to screenplay_pass.reason_client (OpenAI Luna/Sol by default)."""

    def __call__(
        self,
        user: str,
        *,
        system: str = "",
        image_path: Path | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.1,
    ) -> str:
        from screenplay_pass.reason_client import vlm_complete  # type: ignore[import-not-found]

        return vlm_complete(
            user,
            system=system,
            image_path=image_path,
            max_tokens=max_tokens,
            temperature=temperature,
            json_mode=True,
        )


class _LiveOpenAICompleter:
    """Delegate to screenplay_pass.reason_client (OpenAI Sol by default)."""

    def __call__(
        self,
        user: str,
        *,
        system: str = "",
        max_tokens: int = 4096,
        temperature: float = 0.3,
        json_mode: bool = False,
        response_format: dict | None = None,
        json_schema: dict | None = None,
    ) -> str:
        from screenplay_pass.reason_client import reason_complete  # type: ignore[import-not-found]

        return reason_complete(
            user,
            system=system,
            max_tokens=max_tokens,
            temperature=temperature,
            json_mode=json_mode,
            response_format=response_format,
            json_schema=json_schema,
        )


def action_judge(
    *,
    user: str,
    system: str = "",
    image_path: str | Path | None = None,
    max_tokens: int = 4096,
    temperature: float = 0.1,
    repo_root: Path | None = None,
    backend: str | None = None,
) -> dict[str, Any]:
    """Functional judge action — OpenAI live or MockJudge."""
    be = effective_backend(backend)
    if repo_root is not None and be == "live":
        ensure_tools_path(repo_root)
    path = Path(image_path) if image_path else None
    try:
        text = get_judge(backend=backend)(
            user,
            system=system or "",
            image_path=path,
            max_tokens=int(max_tokens),
            temperature=float(temperature),
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "code": 1,
            "error": str(exc),
            "text": "",
            "backend": be,
            "source": "openai" if be == "live" else "mock",
        }
    return {
        "ok": True,
        "code": 0,
        "text": text,
        "backend": be,
        "source": "openai" if be == "live" else "mock",
        "image_path": str(path) if path else None,
    }


def action_complete(
    *,
    user: str,
    system: str = "",
    max_tokens: int = 4096,
    temperature: float = 0.3,
    json_mode: bool = False,
    repo_root: Path | None = None,
    backend: str | None = None,
) -> dict[str, Any]:
    """Functional text-complete action — OpenAI live or MockCompleter."""
    be = effective_backend(backend)
    if repo_root is not None and be == "live":
        ensure_tools_path(repo_root)
    try:
        text = get_completer(backend=backend)(
            user,
            system=system or "",
            max_tokens=int(max_tokens),
            temperature=float(temperature),
            json_mode=bool(json_mode),
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "code": 1,
            "error": str(exc),
            "text": "",
            "backend": be,
            "source": "openai" if be == "live" else "mock",
        }
    return {
        "ok": True,
        "code": 0,
        "text": text,
        "backend": be,
        "source": "openai" if be == "live" else "mock",
    }
