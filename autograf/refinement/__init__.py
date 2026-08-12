"""Constrained, auditable Figure IR refinement."""

from autograf.refinement.engine import refine_figure
from autograf.refinement.models import (
    AddEdge,
    AddGroup,
    AddNode,
    MergeNodes,
    RefinementPlan,
    RefinementResult,
    RemoveNode,
    RenameNode,
    ReorderNodes,
    RemoveEdge,
    SetFigureDesign,
    UpdateNode,
)
from autograf.refinement.patch import apply_refinement_plan
from autograf.refinement.prompt import RefinementPrompt, build_refinement_prompt
from autograf.refinement.provider import RefinementProvider

__all__ = [
    "AddEdge", "AddGroup", "AddNode", "MergeNodes", "RefinementPlan", "RefinementPrompt", "RefinementProvider",
    "RefinementResult", "RemoveNode", "RenameNode", "ReorderNodes",
    "RemoveEdge", "SetFigureDesign", "UpdateNode",
    "apply_refinement_plan", "build_refinement_prompt", "refine_figure",
]
