"""Change sets: who or what made each import, and what it changed.

Every import that commits becomes a change set with a server-assigned id, an *origin* (a label such as
``nightly-pipeline`` or ``web-ui``; ``kind`` says which sort of thing), the authenticated principal, an optional
caller-supplied ``run_id`` (the pipeline's own name for the run), the counts and the list of records that moved.  They go
in an append-only log, ``<project>/config/changesets.jsonl``; every cell the import changed carries the change set id.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

KINDS = ("pipeline", "web-ui", "agent", "manual", "import")
MAX_CHANGES = (
    5000  # per change set in the log (the full list is in the import response)
)
_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.:/@+-]{0,127}$")
_lock = threading.Lock()


def valid_label(value: str) -> bool:
    return bool(_LABEL.match(value))


def new_id(now: float | None = None) -> str:
    t = time.gmtime(now if now is not None else time.time())
    return f"cs-{time.strftime('%Y%m%d-%H%M%S', t)}-{uuid.uuid4().hex[:6]}"


class ChangeSetLog:
    def __init__(self, project_root: Path):
        self.path = Path(project_root) / "config" / "changesets.jsonl"

    def append(self, entry: dict[str, Any]) -> None:
        line = json.dumps(entry, sort_keys=True, ensure_ascii=False)
        with _lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
                fh.flush()
                os.fsync(fh.fileno())

    def all(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue  # a torn last line from a crash; the rest is still good
        return out

    def list(
        self,
        *,
        origin: str | None = None,
        kind: str | None = None,
        run_id: str | None = None,
        principal: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        rows = [
            e
            for e in self.all()
            if (origin is None or e.get("origin") == origin)
            and (kind is None or e.get("kind") == kind)
            and (run_id is None or e.get("run_id") == run_id)
            and (principal is None or e.get("principal") == principal)
        ]
        rows = rows[-max(1, limit) :][::-1]  # newest first
        return [{k: v for k, v in e.items() if k != "changes"} for e in rows]

    def get(self, changeset: str) -> dict[str, Any] | None:
        return next((e for e in self.all() if e.get("id") == changeset), None)
