"""Prompt package construction without making a network request."""

from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict

from autograf.refinement.models import RefinementPlan
from autograf.schema import FigureDocument


SYSTEM_INSTRUCTION = """You deeply refine an evidence-grounded scientific Figure IR.
Return only a RefinementPlan matching the supplied JSON Schema. You may update,
add, merge, remove, or reorder nodes; add or remove edges and groups; and change
the figure design. New scientific components are allowed only when supported by
existing evidence IDs. Never invent evidence IDs, paper claims, code symbols, or
unsupported science. Preserve the user's meaning, prefer concise publication-ready
terminology, and make the smallest coherent set of operations that satisfies the
instruction. A merge target must be one of its source node IDs. A reorder operation
must contain every current node exactly once."""


class RefinementPrompt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    system: str
    user: str
    response_schema: dict
    sketch_path: str | None = None


def build_refinement_prompt(
    document: FigureDocument, instruction: str, sketch_path: str | None = None,
) -> RefinementPrompt:
    if not instruction.strip():
        raise ValueError("refinement instruction cannot be empty")
    context = {
        "instruction": instruction.strip(),
        "figure": document.model_dump(mode="json"),
        "constraints": {
            "existing_node_ids": [node.id for node in document.nodes],
            "existing_evidence_ids": [item.id for item in document.evidence],
            "existing_group_ids": [group.id for group in document.groups],
            "existing_edge_ids": [edge.id for edge in document.edges],
            "allowed_templates": [
                "pipeline-horizontal", "pipeline-vertical", "compact-architecture",
                "grouped-swimlanes", "hierarchical-architecture",
            ],
            "allowed_themes": ["journal", "colorblind", "monochrome"],
            "maximum_operations": 20,
        },
        "sketch_attached": sketch_path is not None,
    }
    return RefinementPrompt(
        system=SYSTEM_INSTRUCTION,
        user=json.dumps(context, ensure_ascii=False, separators=(",", ":")),
        response_schema=RefinementPlan.model_json_schema(),
        sketch_path=sketch_path,
    )
