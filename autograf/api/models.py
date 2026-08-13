"""HTTP request and response contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(ApiModel):
    name: str = Field(min_length=1, max_length=120)


class RefineRequest(ApiModel):
    instruction: str = Field(min_length=1, max_length=4000)
    model: str | None = Field(default=None, max_length=120)
    api_mode: Literal["responses", "chat", "json"] | None = None
    timeout_seconds: float | None = Field(default=None, gt=0, le=600)
    max_retries: int | None = Field(default=None, ge=0, le=5)
    use_sketch: bool = False


class ManualEditRequest(ApiModel):
    document: dict[str, Any]
    instruction: str | None = Field(default=None, max_length=400)


class HtmlManualEditRequest(ApiModel):
    html: str = Field(min_length=200, max_length=2_000_000)
    instruction: str | None = Field(default=None, max_length=400)


class GenerateRequest(ApiModel):
    template_id: Literal[
        "auto", "pipeline-horizontal", "pipeline-vertical", "compact-architecture",
        "grouped-swimlanes", "hierarchical-architecture"
    ] = "auto"
    theme_id: Literal["auto", "journal", "colorblind", "monochrome"] = "auto"
    planning_mode: Literal["rules", "ai", "auto"] = "ai"
    target_figure_type: Literal[
        "method_pipeline", "model_architecture", "system_pipeline"
    ] | None = None
    model: str | None = Field(default=None, max_length=120)
    api_mode: Literal["responses", "chat", "json"] | None = None
    timeout_seconds: float | None = Field(default=None, gt=0, le=600)
    max_retries: int | None = Field(default=None, ge=0, le=5)
    visual_mode: Literal["deterministic", "ai_sketch"] = "deterministic"
    visual_model: str | None = Field(default=None, max_length=120)
    vision_model: str | None = Field(default=None, max_length=120)
    drawer_mode: Literal["deterministic", "ai_html"] = "deterministic"
    drawer_model: str | None = Field(default=None, max_length=120)
    drawer_api_mode: Literal["responses", "chat", "json"] | None = None


class ProjectView(ApiModel):
    id: str
    name: str
    repository_path: str | None = None
    paper_path: str | None = None
    sketch_path: str | None = None
    reference_path: str | None = None
    created_at: str
    updated_at: str


class JobView(ApiModel):
    id: str
    project_id: str | None = None
    figure_id: str | None = None
    kind: str
    status: str
    error: str | None = None
    result: dict[str, Any] | None = None
    created_at: str
    updated_at: str


class FigureView(ApiModel):
    id: str
    project_id: str
    title: str
    current_version: int
    document: dict[str, Any]
    validation: dict[str, Any]
    created_at: str
    updated_at: str


class FigureSummary(ApiModel):
    id: str
    project_id: str
    title: str
    current_version: int
    created_at: str
    updated_at: str


class VersionView(ApiModel):
    figure_id: str
    version: int
    source: str
    instruction: str | None = None
    document: dict[str, Any]
    validation: dict[str, Any]
    provider_audit: dict[str, Any] | None = None
    created_at: str


class VersionSummary(ApiModel):
    figure_id: str
    version: int
    source: str
    instruction: str | None = None
    created_at: str
