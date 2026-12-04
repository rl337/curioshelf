"""In-process studio harness: the Studio UI's actions without Chromium.

    h = StudioHarness()
    h.ok("open_run", run_id="legacy-canon-v0", repo_root=REPO)
    h.ok("select_structure", structure_id="character")
    obs = h.observe()
    assert obs["list_count"] == 40
    h.ok("open_document", entity_id=obs["document_ids"][0])
    assert h.observe()["document"]["kind"] == "character"

Every call goes through ``StudioDesk.do`` — the same verbs the browser drives via
``/api/v1/studio/do``. Stories that pass here pass for the product chrome.
"""

from __future__ import annotations

from typing import Any

from curioshelf.web.session import WebSession, reset_session
from curioshelf.web.studio import TOOLS


class StudioActionFailed(AssertionError):
    def __init__(self, verb: str, result: dict[str, Any]) -> None:
        super().__init__(
            f"{verb} failed: {result.get('error') or result}"
        )
        self.result = result


class StudioHarness:
    """Persona-light driver over ``StudioDesk`` (CMS principal set on open_*)."""

    def __init__(self, session: WebSession | None = None) -> None:
        # Always the session's desk so HTTP /studio/do and harness share chrome state.
        self.session = session or reset_session()
        self.desk = self.session.desk

    def run(self, verb: str, **params: Any) -> dict[str, Any]:
        return self.desk.do(verb, **params)

    def ok(self, verb: str, **params: Any) -> dict[str, Any]:
        res = self.run(verb, **params)
        if not res.get("ok"):
            raise StudioActionFailed(verb, res)
        return res

    def refused(self, verb: str, **params: Any) -> dict[str, Any]:
        res = self.run(verb, **params)
        if res.get("ok"):
            raise AssertionError(f"{verb} was expected to fail but ok=True")
        return res

    def observe(self) -> dict[str, Any]:
        return self.desk.observe()

    @property
    def tools(self) -> tuple[str, ...]:
        return TOOLS
