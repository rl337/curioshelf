"""gen.* tools — shared Comfy/judge/complete entry points (GA-16…18)."""

from __future__ import annotations

from typing import Any

from curioshelf.cms.spec import Arg, Result
from curioshelf.gen.service import DefaultGenService
from curioshelf.tools.registry import tool

# Process-wide mock gen service for tool calls (StudioDesk also holds DI instance).
_GEN = DefaultGenService()


def get_tool_gen() -> DefaultGenService:
    return _GEN


@tool(
    "gen.comfy.health",
    "check Comfy worker health (mock or remote)",
    Arg("backend", default="mock"),
    group="gen",
)
def gen_comfy_health(*, backend: str) -> Result:
    out = _GEN.comfy_health(backend=backend)
    if not out.get("ok"):
        return Result(code=1, data=out, err=[out.get("error") or "unhealthy"])
    return Result(data=out, out=[f"comfy backend={backend} ready"])


@tool(
    "gen.comfy.submit",
    "submit a versioned graph template to Comfy",
    Arg("template_id", help="template id from project gen templates"),
    Arg("seed", type=int, default=0),
    Arg("backend", default="mock"),
    Arg("entity_id", default=None),
    Arg("model", default=None),
    group="gen",
)
def gen_comfy_submit(
    *,
    template_id: str | None,
    seed: int,
    backend: str,
    entity_id: str | None,
    model: str | None,
) -> Result:
    if not template_id:
        return Result(code=2, data={"kind": "usage"}, err=["template_id required"])
    params: dict[str, Any] = {"seed": seed}
    if entity_id:
        params["entity_id"] = entity_id
    if model:
        params["model"] = model
    out = _GEN.comfy_submit(template_id=template_id, params=params, backend=backend)
    if not out.get("ok"):
        return Result(code=1, data=out, err=[str(out.get("error") or "submit failed")])
    return Result(data=out, out=[f"submitted {template_id} seed={seed}"])


@tool(
    "gen.judge",
    "score candidates against template criteria (cached, budgeted)",
    Arg("backend", default="mock"),
    Arg("budget", type=int, default=None),
    group="gen",
)
def gen_judge(*, backend: str, budget: int | None) -> Result:
    # Tool form expects candidates/criteria via prior Studio state; minimal mock path.
    out = _GEN.judge(
        candidates=[{"candidate_id": "demo-0", "seed": 0, "originality_checked": True}],
        criteria=["readable_64px", "originality"],
        backend=backend,
        budget=budget,
    )
    if not out.get("ok"):
        return Result(code=1, data=out, err=[str(out.get("error") or "judge failed")])
    return Result(data=out, out=[f"judged {len(out.get('scores') or [])} candidates"])


@tool(
    "gen.complete",
    "LLM complete with role resolution (advisory never routine)",
    Arg("prompt", help="prompt text"),
    Arg("backend", default="mock"),
    Arg("role", default="casual", choices=("casual", "reason", "advisory")),
    Arg("budget", type=int, default=None),
    group="gen",
)
def gen_complete(
    *,
    prompt: str | None,
    backend: str,
    role: str,
    budget: int | None,
) -> Result:
    if not prompt:
        return Result(code=2, data={"kind": "usage"}, err=["prompt required"])
    out = _GEN.complete(prompt=prompt, backend=backend, role=role, budget=budget)
    if not out.get("ok"):
        return Result(
            code=1, data=out, err=[_GEN.redact(str(out.get("error") or "failed"))]
        )
    return Result(data=out, out=["complete ok"])


@tool(
    "gen.translate",
    "batch translate strings with glossary + placeholder contracts",
    Arg("language", help="target language code"),
    Arg("backend", default="mock"),
    Arg("budget", type=int, default=None),
    Arg("wave", default="wave1"),
    group="gen",
)
def gen_translate(
    *,
    language: str | None,
    backend: str,
    budget: int | None,
    wave: str,
) -> Result:
    if not language:
        return Result(code=2, data={"kind": "usage"}, err=["language required"])
    # Tool path is declarative for jobs; StudioDesk.translate_batch owns project state.
    data = {
        "ok": True,
        "language": language,
        "backend": backend,
        "budget": budget,
        "wave": wave,
        "delegates_to": "StudioDesk.translate_batch",
    }
    return Result(data=data, out=[f"gen.translate {language} queued"])
