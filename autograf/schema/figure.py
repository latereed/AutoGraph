"""Validated, renderer-independent scientific figure representation."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class FigureType(StrEnum):
    METHOD_PIPELINE = "method_pipeline"
    MODEL_ARCHITECTURE = "model_architecture"
    SYSTEM_PIPELINE = "system_pipeline"


class ReadingDirection(StrEnum):
    LEFT_TO_RIGHT = "left_to_right"
    TOP_TO_BOTTOM = "top_to_bottom"


class EvidenceType(StrEnum):
    PAPER = "paper"
    CODE = "code"
    USER = "user"


class NodeRole(StrEnum):
    INPUT = "input"
    PROCESS = "process"
    MODEL = "model"
    DATA = "data"
    DECISION = "decision"
    OUTPUT = "output"


class EdgeRole(StrEnum):
    DATA_FLOW = "data_flow"
    CONTROL_FLOW = "control_flow"
    DEPENDENCY = "dependency"
    CONDITIONAL = "conditional"
    FEEDBACK = "feedback"
    SUPPORTS = "supports"
    PARALLEL = "parallel"
    SEQUENTIAL = "sequential"


class Point(StrictModel):
    x: float
    y: float


class Size(StrictModel):
    width: float = Field(default=180, gt=0)
    height: float = Field(default=72, gt=0)


class Canvas(StrictModel):
    width: float = Field(default=1200, gt=0)
    height: float = Field(default=700, gt=0)
    reading_direction: ReadingDirection = ReadingDirection.LEFT_TO_RIGHT
    margin: float = Field(default=48, ge=0)


class EvidenceRef(StrictModel):
    id: str = Field(min_length=1)
    type: EvidenceType
    source: str = Field(min_length=1)
    path: str | None = None
    symbol: str | None = None
    line_start: int | None = Field(default=None, ge=1)
    line_end: int | None = Field(default=None, ge=1)
    page: int | None = Field(default=None, ge=1)
    section: str | None = None
    quote: str | None = None
    confidence: float = Field(default=1.0, ge=0, le=1)

    @model_validator(mode="after")
    def validate_locator(self) -> EvidenceRef:
        if self.type == EvidenceType.CODE and not self.path:
            raise ValueError("code evidence requires path")
        if self.type == EvidenceType.PAPER and not (self.page or self.section):
            raise ValueError("paper evidence requires page or section")
        if self.line_end and self.line_start and self.line_end < self.line_start:
            raise ValueError("line_end cannot be before line_start")
        return self


class Group(StrictModel):
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    description: str | None = None


class Node(StrictModel):
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    role: NodeRole = NodeRole.PROCESS
    description: str | None = None
    group_id: str | None = None
    position: Point | None = None
    size: Size = Field(default_factory=Size)
    evidence_ids: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class Edge(StrictModel):
    id: str = Field(min_length=1)
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    label: str | None = None
    role: EdgeRole = EdgeRole.DATA_FLOW
    evidence_ids: list[str] = Field(default_factory=list)


class FigureDocument(StrictModel):
    schema_version: str = "1.0"
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    figure_type: FigureType
    canvas: Canvas = Field(default_factory=Canvas)
    groups: list[Group] = Field(default_factory=list)
    nodes: list[Node] = Field(min_length=1)
    edges: list[Edge] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_references(self) -> FigureDocument:
        self._require_unique("group", [item.id for item in self.groups])
        self._require_unique("node", [item.id for item in self.nodes])
        self._require_unique("edge", [item.id for item in self.edges])
        self._require_unique("evidence", [item.id for item in self.evidence])
        group_ids = {item.id for item in self.groups}
        node_ids = {item.id for item in self.nodes}
        evidence_ids = {item.id for item in self.evidence}
        for node in self.nodes:
            if node.group_id and node.group_id not in group_ids:
                raise ValueError(f"node {node.id!r} references unknown group {node.group_id!r}")
            self._require_known_evidence(f"node {node.id!r}", node.evidence_ids, evidence_ids)
        for edge in self.edges:
            if edge.source not in node_ids or edge.target not in node_ids:
                raise ValueError(f"edge {edge.id!r} references an unknown node")
            if edge.source == edge.target:
                raise ValueError(f"edge {edge.id!r} cannot connect a node to itself")
            self._require_known_evidence(f"edge {edge.id!r}", edge.evidence_ids, evidence_ids)
        return self

    @staticmethod
    def _require_unique(kind: str, values: list[str]) -> None:
        seen: set[str] = set()
        duplicates: set[str] = set()
        for value in values:
            (duplicates if value in seen else seen).add(value)
        if duplicates:
            raise ValueError(f"duplicate {kind} ids: {', '.join(sorted(duplicates))}")

    @staticmethod
    def _require_known_evidence(owner: str, refs: list[str], known: set[str]) -> None:
        unknown = sorted(set(refs) - known)
        if unknown:
            raise ValueError(f"{owner} references unknown evidence: {', '.join(unknown)}")
