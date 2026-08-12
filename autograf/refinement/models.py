"""Typed operations accepted from an LLM refinement provider."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from autograf.schema import EdgeRole, FigureDocument, FigureType, NodeRole
from autograf.validation import ValidationReport


class RefinementModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RenameNode(RefinementModel):
    op: Literal["rename_node"] = "rename_node"
    node_id: str = Field(min_length=1)
    label: str = Field(min_length=1, max_length=80)


class MergeNodes(RefinementModel):
    op: Literal["merge_nodes"] = "merge_nodes"
    source_ids: list[str] = Field(min_length=2)
    target_id: str = Field(min_length=1)
    label: str = Field(min_length=1, max_length=80)
    role: NodeRole | None = None


class RemoveNode(RefinementModel):
    op: Literal["remove_node"] = "remove_node"
    node_id: str = Field(min_length=1)
    reconnect: bool = True


class ReorderNodes(RefinementModel):
    op: Literal["reorder_nodes"] = "reorder_nodes"
    node_ids: list[str] = Field(min_length=1)


class UpdateNode(RefinementModel):
    op: Literal["update_node"] = "update_node"
    node_id: str = Field(min_length=1)
    label: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    role: NodeRole | None = None
    group_id: str | None = None
    evidence_ids: list[str] | None = Field(default=None, min_length=1, max_length=20)
    visual_importance: Literal["primary", "secondary", "supporting"] | None = None


class AddNode(RefinementModel):
    op: Literal["add_node"] = "add_node"
    node_id: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=500)
    role: NodeRole
    group_id: str | None = None
    evidence_ids: list[str] = Field(min_length=1, max_length=20)
    visual_importance: Literal["primary", "secondary", "supporting"] = "secondary"


class AddEdge(RefinementModel):
    op: Literal["add_edge"] = "add_edge"
    edge_id: str = Field(min_length=1, max_length=80)
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    role: EdgeRole = EdgeRole.DATA_FLOW
    label: str | None = Field(default=None, max_length=80)
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)


class RemoveEdge(RefinementModel):
    op: Literal["remove_edge"] = "remove_edge"
    edge_id: str = Field(min_length=1)


class AddGroup(RefinementModel):
    op: Literal["add_group"] = "add_group"
    group_id: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=300)


class SetFigureDesign(RefinementModel):
    op: Literal["set_figure_design"] = "set_figure_design"
    title: str | None = Field(default=None, min_length=1, max_length=160)
    figure_type: FigureType | None = None
    template_id: Literal[
        "pipeline-horizontal", "pipeline-vertical", "compact-architecture",
        "grouped-swimlanes", "hierarchical-architecture"
    ] | None = None
    theme_id: Literal["journal", "colorblind", "monochrome"] | None = None


RefinementOperation = Annotated[
    RenameNode | MergeNodes | RemoveNode | ReorderNodes | UpdateNode | AddNode |
    AddEdge | RemoveEdge | AddGroup | SetFigureDesign,
    Field(discriminator="op"),
]


class RefinementPlan(RefinementModel):
    rationale: str = Field(min_length=1, max_length=1000)
    operations: list[RefinementOperation] = Field(min_length=1, max_length=20)


class OperationAudit(RefinementModel):
    index: int = Field(ge=0)
    operation: str
    status: Literal["applied", "rejected"]
    detail: str


class ProviderCallAudit(RefinementModel):
    provider: str
    api_mode: Literal["responses", "chat", "json"] | None = None
    model_requested: str
    model_returned: str | None = None
    response_id: str | None = None
    status: Literal["completed", "refused", "error"]
    attempts: int = Field(ge=1)
    duration_ms: int = Field(ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)
    cached_tokens: int | None = Field(default=None, ge=0)
    error: str | None = None


class RefinementResult(RefinementModel):
    accepted: bool
    instruction: str
    plan: RefinementPlan | None = None
    original_document: FigureDocument
    proposed_document: FigureDocument | None = None
    final_document: FigureDocument
    validation: ValidationReport
    audit: list[OperationAudit]
    provider_call: ProviderCallAudit | None = None
    rejection_reason: str | None = None
