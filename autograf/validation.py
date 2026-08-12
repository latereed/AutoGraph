"""Scientific structure checks for generated Figure IR."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from autograf.schema import FigureDocument, NodeRole


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


class ValidationIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    severity: Severity
    code: str
    message: str
    node_ids: list[str] = Field(default_factory=list)


class ValidationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    figure_id: str
    valid: bool
    errors: int
    warnings: int
    issues: list[ValidationIssue]


def validate_scientific_structure(document: FigureDocument) -> ValidationReport:
    issues: list[ValidationIssue] = []
    node_ids = {node.id for node in document.nodes}
    degree = dict.fromkeys(node_ids, 0)
    outgoing: dict[str, list[str]] = defaultdict(list)
    for edge in document.edges:
        degree[edge.source] += 1
        degree[edge.target] += 1
        outgoing[edge.source].append(edge.target)

    missing_evidence = [node.id for node in document.nodes if not node.evidence_ids]
    _append(issues, bool(missing_evidence), Severity.ERROR, "missing_evidence",
            "Automatically planned nodes must cite code evidence.", missing_evidence)
    isolated = [node_id for node_id, value in degree.items() if value == 0 and len(node_ids) > 1]
    _append(issues, bool(isolated), Severity.ERROR, "isolated_nodes",
            "Nodes are disconnected from the figure flow.", isolated)
    duplicates = [label for label, count in Counter(node.label.lower() for node in document.nodes).items() if count > 1]
    duplicate_ids = [node.id for node in document.nodes if node.label.lower() in duplicates]
    _append(issues, bool(duplicates), Severity.WARNING, "duplicate_labels",
            "Multiple nodes have the same visible label.", duplicate_ids)
    inputs = [node.id for node in document.nodes if node.role == NodeRole.INPUT]
    outputs = [node.id for node in document.nodes if node.role == NodeRole.OUTPUT]
    _append(issues, not inputs, Severity.WARNING, "missing_input", "No explicit input node was detected.")
    _append(issues, not outputs, Severity.WARNING, "missing_output", "No explicit output node was detected.")
    unreachable = _unreachable_outputs(inputs, outputs, outgoing)
    _append(issues, bool(unreachable), Severity.ERROR, "unreachable_output",
            "Output nodes cannot be reached from an input node.", unreachable)
    cycle_nodes = _cycle_nodes(node_ids, outgoing)
    _append(issues, bool(cycle_nodes), Severity.WARNING, "cyclic_flow",
            "The primary data flow contains a cycle.", sorted(cycle_nodes))
    _append(issues, len(document.nodes) > 12, Severity.WARNING, "high_detail",
            "The figure contains more than 12 primary nodes.")
    errors = sum(issue.severity == Severity.ERROR for issue in issues)
    warnings = len(issues) - errors
    return ValidationReport(
        figure_id=document.id, valid=errors == 0, errors=errors,
        warnings=warnings, issues=issues,
    )


def _append(issues: list[ValidationIssue], condition: bool, severity: Severity,
            code: str, message: str, node_ids: list[str] | None = None) -> None:
    if condition:
        issues.append(ValidationIssue(
            severity=severity, code=code, message=message, node_ids=node_ids or [],
        ))


def _unreachable_outputs(inputs: list[str], outputs: list[str],
                         outgoing: dict[str, list[str]]) -> list[str]:
    if not inputs or not outputs:
        return []
    visited = set(inputs)
    queue = deque(inputs)
    while queue:
        for target in outgoing[queue.popleft()]:
            if target not in visited:
                visited.add(target)
                queue.append(target)
    return [node_id for node_id in outputs if node_id not in visited]


def _cycle_nodes(node_ids: set[str], outgoing: dict[str, list[str]]) -> set[str]:
    state: dict[str, int] = dict.fromkeys(node_ids, 0)
    stack: list[str] = []
    cycles: set[str] = set()

    def visit(node_id: str) -> None:
        state[node_id] = 1
        stack.append(node_id)
        for target in outgoing[node_id]:
            if state[target] == 0:
                visit(target)
            elif state[target] == 1:
                cycles.update(stack[stack.index(target):])
        stack.pop()
        state[node_id] = 2

    for node_id in node_ids:
        if state[node_id] == 0:
            visit(node_id)
    return cycles
