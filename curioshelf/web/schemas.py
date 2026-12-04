"""Pydantic request bodies for the CurioShelf REST API."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str
    path: Optional[str] = None
    author: str = ""
    description: str = ""
    mode: str = Field(default="game", pattern="^(game|cms|both)$")
    universe_id: Optional[str] = None


class ProjectOpen(BaseModel):
    path: str


class SourceImport(BaseModel):
    file_path: str


class ObjectCreate(BaseModel):
    name: str
    source_id: Optional[str] = None
    template_name: Optional[str] = None


class TemplateCreate(BaseModel):
    name: str
    description: str = ""
    required_views: list[str] = Field(default_factory=lambda: ["front", "back"])


class TemplateAssign(BaseModel):
    object_id: str
    template_name: str


class SliceCreate(BaseModel):
    object_id: str
    view_name: str
    source_id: str
    x: int
    y: int
    width: int
    height: int
    layer: str = "concept"


class CmsOpen(BaseModel):
    universe: str
    repo_root: Optional[str] = None
    principal: str = "rafe.eggleston"


class CmsOpenRun(BaseModel):
    """Open a comic/VD run isolate DB as the active graph (universe project view)."""

    run_id: str
    repo_root: Optional[str] = None
    principal: str = "rafe.eggleston"


class CmsLs(BaseModel):
    rev: str = "main"
    type: Optional[str] = None


class CmsShow(BaseModel):
    rev: str
    record_id: str
    aspect: Optional[str] = None


class CmsMediaAdd(BaseModel):
    branch: str
    record_id: str
    file_path: str
    mime: Optional[str] = None
    role: Optional[str] = None
    subject: Optional[str] = None
    message: Optional[str] = None


class CmsOp(BaseModel):
    """Generic CMS op for instrumentation (same registry as CLI/harness)."""

    name: str
    params: dict[str, Any] = Field(default_factory=dict)


class StudioDo(BaseModel):
    """Studio chrome verb — same surface as StudioHarness / the browser desk."""

    verb: str
    params: dict[str, Any] = Field(default_factory=dict)


class ToolExecute(BaseModel):
    """Run a registered CurioShelf tool (sprites.generate_sheet, …)."""

    name: str
    params: dict[str, Any] = Field(default_factory=dict)
