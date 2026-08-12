"""Renderer-independent visual design contracts.

These models describe visual intent and component bindings. They deliberately do
not contain final pixel coordinates, which remain the renderer/layout engine's job.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class DesignModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReferenceRecord(DesignModel):
    id: str = Field(min_length=1, max_length=100)
    source_url: str | None = None
    title: str | None = Field(default=None, max_length=200)
    caption: str | None = Field(default=None, max_length=800)
    figure_type: str | None = Field(default=None, max_length=80)
    license: str | None = Field(default=None, max_length=200)
    local_path: str | None = None
    similarity: float | None = Field(default=None, ge=0, le=1)


class AssetRequest(DesignModel):
    id: str = Field(min_length=1, max_length=100)
    concept: str = Field(min_length=1, max_length=240)
    component_type: str = Field(min_length=1, max_length=80)
    source_mode: Literal["component_library", "user_asset", "generated_asset"] = "component_library"
    license_required: bool = True
    notes: str | None = Field(default=None, max_length=400)


class DesignPanel(DesignModel):
    id: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=120)
    purpose: str = Field(min_length=1, max_length=400)
    component_ids: list[str] = Field(default_factory=list, max_length=40)
    reading_order: int = Field(ge=0, le=30)


class DesignComponent(DesignModel):
    id: str = Field(min_length=1, max_length=100)
    component_type: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=200)
    panel_id: str = Field(min_length=1, max_length=80)
    source_node_ids: list[str] = Field(min_length=1, max_length=20)
    visual_importance: Literal["primary", "secondary", "supporting"] = "secondary"
    suggested_width: Literal["compact", "standard", "wide"] = "standard"
    layout_hint: Literal["main_path", "branch", "feedback", "callout", "detail"] = "main_path"
    style_tokens: dict[str, str] = Field(default_factory=dict, max_length=20)


class DesignConnection(DesignModel):
    id: str = Field(min_length=1, max_length=100)
    source_component_id: str = Field(min_length=1, max_length=100)
    target_component_id: str = Field(min_length=1, max_length=100)
    relation: str = Field(min_length=1, max_length=80)
    label: str | None = Field(default=None, max_length=120)
    visual_priority: Literal["primary", "secondary", "contextual"] = "secondary"
    visible_by_default: bool = True


class VisualBrief(DesignModel):
    story: str = Field(min_length=1, max_length=1200)
    figure_type: str = Field(min_length=1, max_length=80)
    panels: list[DesignPanel] = Field(min_length=1, max_length=12)
    main_path_node_ids: list[str] = Field(min_length=1, max_length=40)
    secondary_node_ids: list[str] = Field(default_factory=list, max_length=60)
    emphasis: list[str] = Field(default_factory=list, max_length=20)
    references: list[ReferenceRecord] = Field(default_factory=list, max_length=20)
    asset_requests: list[AssetRequest] = Field(default_factory=list, max_length=40)
    constraints: dict[str, Any] = Field(default_factory=dict)


class VisualDesignDocument(DesignModel):
    schema_version: str = "1.0"
    source_figure_id: str = Field(min_length=1)
    brief: VisualBrief
    components: list[DesignComponent] = Field(min_length=1, max_length=100)
    connections: list[DesignConnection] = Field(default_factory=list, max_length=160)
    stage_relations: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    theme_id: str = "journal"
    template_id: str = "pipeline-horizontal"
    metadata: dict[str, Any] = Field(default_factory=dict)
