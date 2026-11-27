"""CMS session: open a universe repository + CAS for production asset work.

Game Source/Object/Template mode (``AssetManager``) remains separate; a project may
use either or both. Hosts call ``paths.configure`` (or pass roots here) before media ops.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curioshelf.c23s import paths as c23s_paths
from curioshelf.c23s.api import C23s, open_c23s, open_universe
from curioshelf.c23s.authz import Principal
from curioshelf.c23s.vcs.repository import Repository
from curioshelf.cms.core import Context, execute
from curioshelf.cms.spec import Result


@dataclass
class CmsSession:
    """In-process handle on one universe CMS repository."""

    api: C23s
    universe: str | None
    repo_root: Path
    principal: str = "rafe.eggleston"

    @classmethod
    def open(
        cls,
        *,
        repo_root: Path,
        universe: str | None = None,
        db: Path | None = None,
        c23s_root: Path | None = None,
        cas_root: Path | None = None,
        principal: str = "rafe.eggleston",
    ) -> CmsSession:
        c23s_paths.configure(
            root=repo_root,
            c23s_root=c23s_root,
            cas_root=cas_root,
        )
        if db is not None:
            api = open_c23s(db)
        elif universe:
            api = open_universe(universe)
        else:
            raise ValueError("CmsSession.open requires universe= or db=")
        return cls(api=api, universe=universe, repo_root=Path(repo_root), principal=principal)

    def repository(self) -> Repository:
        return self.api.repository()

    def who(self) -> Principal:
        return Principal(self.principal)

    def context(self) -> Context:
        return Context(
            principal=self.principal,
            universe=self.universe,
            db=self.api.store.db_path,
            repo_root=self.repo_root,
            api_=self.api,
        )

    def run(self, op: str, **params: Any) -> Result:
        return execute(self.context(), op, params)

    def ls(self, rev: str = "main", *, type: str | None = None) -> dict[str, Any]:
        r = self.run("ls", rev=rev, type=type)
        return r.data if r.ok else {}

    def media_add(
        self,
        *,
        branch: str,
        record_id: str,
        file: Path | str,
        mime: str | None = None,
        role: str | None = None,
        subject: str | None = None,
        message: str | None = None,
    ) -> Result:
        return self.run(
            "media-add",
            branch=branch,
            record_id=record_id,
            file=str(file),
            mime=mime,
            role=role,
            subject=subject,
            message=message,
        )
