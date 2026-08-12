"""Strict contracts for evidence-grounded paper/code figure planning."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from autograf.schema import EdgeRole, FigureType, NodeRole, ReadingDirection


class PlanningModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MethodStage(StrEnum):
    """Common examples, retained as convenience values rather than a closed taxonomy."""
    INPUT = "input"
    PREPROCESSING = "preprocessing"
    MODEL = "model"
    TRAINING_OBJECTIVE = "training_objective"
    INFERENCE = "inference"
    OUTPUT = "output"


class PlannedStage(PlanningModel):
    id: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=300)
    order: int = Field(ge=0, le=30)


class StageRelation(PlanningModel):
    source: str = Field(min_length=1, max_length=80)
    target: str = Field(min_length=1, max_length=80)
    relation: Literal[
        "sequential", "parallel", "conditional", "depends_on", "feedback", "supports",
    ]
    description: str = Field(min_length=1, max_length=300)
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)


class PlannedGroup(PlanningModel):
    id: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=300)


class PlannedNode(PlanningModel):
    id: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=80)
    # A string is intentional: the planner may invent domain-specific stages.
    stage: str = Field(min_length=1, max_length=80)
    role: NodeRole
    description: str = Field(min_length=1, max_length=500)
    group_id: str | None = None
    evidence_ids: list[str] = Field(min_length=1, max_length=20)
    visual_importance: Literal["primary", "secondary", "supporting"] = "secondary"


class PlannedEdge(PlanningModel):
    id: str = Field(min_length=1, max_length=80)
    source: str = Field(min_length=1, max_length=80)
    target: str = Field(min_length=1, max_length=80)
    role: EdgeRole = EdgeRole.DATA_FLOW
    label: str | None = Field(default=None, max_length=80)
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("role", mode="before")
    @classmethod
    def normalize_role(cls, value):
        if isinstance(value, EdgeRole):
            return value
        text = str(value or "data_flow").strip().lower().replace("-", "_").replace(" ", "_")
        exact = {item.value for item in EdgeRole}
        if text in exact:
            return text
        if any(term in text for term in ("feedback", "loop", "iterat", "recurrent")):
            return EdgeRole.FEEDBACK
        if any(term in text for term in ("condition", "branch", "gate", "decision")):
            return EdgeRole.CONDITIONAL
        if "parallel" in text or "concurrent" in text:
            return EdgeRole.PARALLEL
        if "support" in text or "assist" in text:
            return EdgeRole.SUPPORTS
        if "depend" in text or "require" in text:
            return EdgeRole.DEPENDENCY
        if "control" in text or "trigger" in text:
            return EdgeRole.CONTROL_FLOW
        if "sequence" in text or "serial" in text:
            return EdgeRole.SEQUENTIAL
        return EdgeRole.DATA_FLOW


class SemanticAlignment(PlanningModel):
    paper_evidence_ids: list[str] = Field(min_length=1, max_length=20)
    code_evidence_ids: list[str] = Field(min_length=1, max_length=20)
    relation: Literal["implements", "supports", "approximates", "contradicts"]
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(min_length=1, max_length=500)


class Inconsistency(PlanningModel):
    severity: Literal["info", "warning", "error"]
    paper_evidence_ids: list[str] = Field(default_factory=list, max_length=20)
    code_evidence_ids: list[str] = Field(default_factory=list, max_length=20)
    message: str = Field(min_length=1, max_length=600)
    suggestion: str | None = Field(default=None, max_length=400)


class VisualSpecification(PlanningModel):
    canvas_width: int = Field(ge=1000, le=3000)
    canvas_height: int = Field(ge=600, le=2000)
    aspect_ratio: float = Field(ge=0.8, le=4)
    sketch_size: Literal["1024x1024", "1536x1024", "1024x1536"]
    reading_direction: ReadingDirection
    panel_columns: int = Field(ge=1, le=4)
    max_components_per_row: int = Field(ge=2, le=8)
    layout_strategy: str = Field(min_length=1, max_length=600)
    panel_arrangement: str = Field(min_length=1, max_length=400)
    feedback_routing: str = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def validate_ratio(self):
        if abs(self.canvas_width / self.canvas_height - self.aspect_ratio) > 0.08:
            raise ValueError("aspect_ratio must match canvas_width / canvas_height")
        return self


class JointFigurePlan(PlanningModel):
    title: str = Field(min_length=1, max_length=160)
    figure_type: FigureType
    template_id: Literal[
        "pipeline-horizontal", "pipeline-vertical", "compact-architecture",
        "grouped-swimlanes", "hierarchical-architecture"
    ]
    theme_id: Literal["journal", "colorblind", "monochrome"]
    visual_specification: VisualSpecification
    rationale: str = Field(min_length=1, max_length=1200)
    stages: list[PlannedStage] = Field(default_factory=list, max_length=12)
    stage_relations: list[StageRelation] = Field(default_factory=list, max_length=30)
    groups: list[PlannedGroup] = Field(default_factory=list, max_length=12)
    nodes: list[PlannedNode] = Field(min_length=1, max_length=30)
    edges: list[PlannedEdge] = Field(default_factory=list, max_length=50)
    alignments: list[SemanticAlignment] = Field(default_factory=list, max_length=80)
    inconsistencies: list[Inconsistency] = Field(default_factory=list, max_length=30)
    sketch_guidance_applied: bool = False
