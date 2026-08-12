"""Deterministic application of constrained refinement operations."""

from __future__ import annotations

from collections import defaultdict

from autograf.refinement.models import (
    AddEdge,
    AddGroup,
    AddNode,
    MergeNodes,
    OperationAudit,
    RefinementPlan,
    RemoveNode,
    RenameNode,
    ReorderNodes,
    RemoveEdge,
    SetFigureDesign,
    UpdateNode,
)
from autograf.presets import apply_presets
from autograf.schema import Edge, FigureDocument, Group, Node


class RefinementError(ValueError):
    def __init__(self, message: str, audit: list[OperationAudit] | None = None) -> None:
        super().__init__(message)
        self.audit = audit or []


def apply_refinement_plan(
    document: FigureDocument, plan: RefinementPlan,
) -> tuple[FigureDocument, list[OperationAudit]]:
    candidate = document.model_copy(deep=True)
    audit: list[OperationAudit] = []
    for index, operation in enumerate(plan.operations):
        try:
            if isinstance(operation, RenameNode):
                detail = _rename(candidate, operation)
            elif isinstance(operation, MergeNodes):
                detail = _merge(candidate, operation)
            elif isinstance(operation, RemoveNode):
                detail = _remove(candidate, operation)
            elif isinstance(operation, ReorderNodes):
                detail = _reorder(candidate, operation)
            elif isinstance(operation, UpdateNode):
                detail = _update_node(candidate, operation)
            elif isinstance(operation, AddNode):
                detail = _add_node(candidate, operation)
            elif isinstance(operation, AddEdge):
                detail = _add_edge(candidate, operation)
            elif isinstance(operation, RemoveEdge):
                detail = _remove_edge(candidate, operation)
            elif isinstance(operation, AddGroup):
                detail = _add_group(candidate, operation)
            elif isinstance(operation, SetFigureDesign):
                detail = _set_design(candidate, operation)
            else:
                raise RefinementError(f"unsupported operation: {operation.op}")
            audit.append(OperationAudit(
                index=index, operation=operation.op, status="applied", detail=detail,
            ))
        except RefinementError as exc:
            audit.append(OperationAudit(
                index=index, operation=operation.op, status="rejected", detail=str(exc),
            ))
            raise RefinementError(str(exc), audit) from exc
    validated = FigureDocument.model_validate(candidate.model_dump(mode="python"))
    return validated, audit


def _rename(document: FigureDocument, operation: RenameNode) -> str:
    node = _node(document, operation.node_id)
    previous = node.label
    node.label = operation.label.strip()
    return f"renamed {operation.node_id!r} from {previous!r} to {node.label!r}"


def _merge(document: FigureDocument, operation: MergeNodes) -> str:
    source_ids = list(dict.fromkeys(operation.source_ids))
    if len(source_ids) < 2:
        raise RefinementError("merge_nodes requires at least two distinct source IDs")
    if operation.target_id not in source_ids:
        raise RefinementError("merge target must be one of the source nodes")
    source_nodes = [_node(document, node_id) for node_id in source_ids]
    target = _node(document, operation.target_id)
    target.label = operation.label.strip()
    if operation.role is not None:
        target.role = operation.role
    target.evidence_ids = _unique(item for node in source_nodes for item in node.evidence_ids)
    code_symbols = [
        symbol for node in source_nodes
        for symbol in node.metadata.get("code_symbols", [])
    ]
    target.metadata["code_symbols"] = sorted(set(code_symbols))
    target.metadata["merged_from"] = source_ids
    removed = set(source_ids) - {operation.target_id}
    rewritten_edges = _rewrite_edges(document.edges, removed, operation.target_id)
    retained_nodes = [node for node in document.nodes if node.id not in removed]
    # Apply references first so assignment validation never sees dangling edges.
    document.edges = rewritten_edges
    document.nodes = retained_nodes
    return f"merged {', '.join(source_ids)} into {operation.target_id!r}"


def _remove(document: FigureDocument, operation: RemoveNode) -> str:
    _node(document, operation.node_id)
    if len(document.nodes) == 1:
        raise RefinementError("cannot remove the only node in a figure")
    incoming = [edge for edge in document.edges if edge.target == operation.node_id]
    outgoing = [edge for edge in document.edges if edge.source == operation.node_id]
    retained = [edge for edge in document.edges
                if edge.source != operation.node_id and edge.target != operation.node_id]
    if operation.reconnect:
        existing = {(edge.source, edge.target) for edge in retained}
        counter = 0
        for before in incoming:
            for after in outgoing:
                pair = (before.source, after.target)
                if pair[0] == pair[1] or pair in existing:
                    continue
                retained.append(Edge(
                    id=f"refined-{operation.node_id}-{counter}",
                    source=pair[0], target=pair[1],
                    evidence_ids=_unique([*before.evidence_ids, *after.evidence_ids]),
                ))
                existing.add(pair)
                counter += 1
    document.edges = retained
    document.nodes = [node for node in document.nodes if node.id != operation.node_id]
    return f"removed {operation.node_id!r} with reconnect={operation.reconnect}"


def _reorder(document: FigureDocument, operation: ReorderNodes) -> str:
    requested = operation.node_ids
    current = [node.id for node in document.nodes]
    if len(requested) != len(set(requested)):
        raise RefinementError("reorder_nodes contains duplicate node IDs")
    if set(requested) != set(current):
        raise RefinementError("reorder_nodes must contain every current node exactly once")
    lookup = {node.id: node for node in document.nodes}
    document.nodes = [lookup[node_id] for node_id in requested]
    return "reordered nodes"


def _update_node(document: FigureDocument, operation: UpdateNode) -> str:
    node = _node(document, operation.node_id)
    if operation.label is not None:
        node.label = operation.label.strip()
    if operation.description is not None:
        node.description = operation.description.strip() or None
    if operation.role is not None:
        node.role = operation.role
    if operation.group_id is not None:
        _require_group(document, operation.group_id)
        node.group_id = operation.group_id
    if operation.evidence_ids is not None:
        _require_evidence(document, operation.evidence_ids)
        node.evidence_ids = _unique(operation.evidence_ids)
    if operation.visual_importance is not None:
        node.metadata["visual_importance"] = operation.visual_importance
    return f"updated {operation.node_id!r}"


def _add_node(document: FigureDocument, operation: AddNode) -> str:
    if operation.node_id in {node.id for node in document.nodes}:
        raise RefinementError(f"duplicate node ID: {operation.node_id}")
    if operation.group_id is not None:
        _require_group(document, operation.group_id)
    _require_evidence(document, operation.evidence_ids)
    document.nodes.append(Node(
        id=operation.node_id, label=operation.label, role=operation.role,
        description=operation.description, group_id=operation.group_id,
        evidence_ids=_unique(operation.evidence_ids),
        metadata={"visual_importance": operation.visual_importance, "planner": "ai_refinement"},
    ))
    return f"added node {operation.node_id!r}"


def _add_edge(document: FigureDocument, operation: AddEdge) -> str:
    if operation.edge_id in {edge.id for edge in document.edges}:
        raise RefinementError(f"duplicate edge ID: {operation.edge_id}")
    _node(document, operation.source)
    _node(document, operation.target)
    if operation.source == operation.target:
        raise RefinementError("an edge cannot connect a node to itself")
    _require_evidence(document, operation.evidence_ids)
    document.edges.append(Edge(
        id=operation.edge_id, source=operation.source, target=operation.target,
        role=operation.role, label=operation.label,
        evidence_ids=_unique(operation.evidence_ids),
    ))
    return f"added edge {operation.edge_id!r}"


def _remove_edge(document: FigureDocument, operation: RemoveEdge) -> str:
    if operation.edge_id not in {edge.id for edge in document.edges}:
        raise RefinementError(f"unknown edge ID: {operation.edge_id}")
    document.edges = [edge for edge in document.edges if edge.id != operation.edge_id]
    return f"removed edge {operation.edge_id!r}"


def _add_group(document: FigureDocument, operation: AddGroup) -> str:
    if operation.group_id in {group.id for group in document.groups}:
        raise RefinementError(f"duplicate group ID: {operation.group_id}")
    document.groups.append(Group(
        id=operation.group_id, label=operation.label, description=operation.description,
    ))
    return f"added group {operation.group_id!r}"


def _set_design(document: FigureDocument, operation: SetFigureDesign) -> str:
    if operation.title is not None:
        document.title = operation.title.strip()
    if operation.figure_type is not None:
        document.figure_type = operation.figure_type
    template = operation.template_id or str(document.metadata.get("template_id", "pipeline-horizontal"))
    theme = operation.theme_id or str(document.metadata.get("theme_id", "journal"))
    styled = apply_presets(document, template, theme)
    document.canvas = styled.canvas
    document.nodes = styled.nodes
    document.metadata = styled.metadata
    return f"set figure design to {template!r} with {theme!r}"


def _node(document: FigureDocument, node_id: str):
    for node in document.nodes:
        if node.id == node_id:
            return node
    raise RefinementError(f"unknown node ID: {node_id}")


def _require_group(document: FigureDocument, group_id: str) -> None:
    if group_id not in {group.id for group in document.groups}:
        raise RefinementError(f"unknown group ID: {group_id}")


def _require_evidence(document: FigureDocument, evidence_ids: list[str]) -> None:
    unknown = sorted(set(evidence_ids) - {item.id for item in document.evidence})
    if unknown:
        raise RefinementError(f"unknown evidence IDs: {', '.join(unknown)}")


def _rewrite_edges(edges: list[Edge], removed: set[str], target_id: str) -> list[Edge]:
    grouped: dict[tuple[str, str], list[Edge]] = defaultdict(list)
    for edge in edges:
        source = target_id if edge.source in removed else edge.source
        target = target_id if edge.target in removed else edge.target
        if source != target:
            grouped[(source, target)].append(edge)
    rewritten: list[Edge] = []
    for (source, target), peers in grouped.items():
        first = peers[0].model_copy(deep=True)
        first.source = source
        first.target = target
        first.evidence_ids = _unique(item for edge in peers for item in edge.evidence_ids)
        rewritten.append(first)
    return rewritten


def _unique(values) -> list[str]:
    return list(dict.fromkeys(values))
