"""Compile scientific Figure IR into an auditable visual design brief."""

from __future__ import annotations

from collections import defaultdict, deque

from autograf.design.models import (
    AssetRequest, DesignComponent, DesignConnection, DesignPanel, ReferenceRecord, VisualBrief,
    VisualDesignDocument,
)
from autograf.schema import FigureDocument, NodeRole


def build_visual_design(
    document: FigureDocument, references: list[ReferenceRecord] | None = None,
) -> VisualDesignDocument:
    node_by_id = {node.id: node for node in document.nodes}
    panels, panel_by_group = _build_panels(document)
    components: list[DesignComponent] = []
    assets: list[AssetRequest] = []
    for node in document.nodes:
        panel_id = panel_by_group.get(node.group_id or "", panels[0].id)
        component_type = _component_type(node.role, node.label)
        layout_hint = _layout_hint(node.id, document)
        components.append(DesignComponent(
            id=f"component-{node.id}", component_type=component_type,
            label=node.label, panel_id=panel_id, source_node_ids=[node.id],
            visual_importance=node.metadata.get("visual_importance", "secondary"),
            suggested_width="wide" if node.metadata.get("visual_importance") == "primary" else "standard",
            layout_hint=layout_hint,
        ))
        if component_type not in {"process", "data", "output"}:
            assets.append(AssetRequest(
                id=f"asset-{node.id}", concept=node.label, component_type=component_type,
                notes="Prefer an editable SVG component; do not bake scientific labels into a bitmap.",
            ))
    for panel in panels:
        panel.component_ids = [item.id for item in components if item.panel_id == panel.id]
    primary = _derive_main_path(document)
    brief = VisualBrief(
        story=document.metadata.get("planning_rationale") or document.title,
        figure_type=document.figure_type.value,
        panels=panels, main_path_node_ids=primary[:40],
        secondary_node_ids=[node.id for node in document.nodes if node.id not in primary],
        emphasis=[node.label for node in node_by_id.values() if node.id in primary[:8]],
        references=references or [], asset_requests=assets,
        constraints={
            "renderer": "react-svg",
            "editable": True,
            "final_export": ["svg", "pdf", "png"],
            "minimum_font_pt": 8,
            "max_palette_roles": 6,
            "visual_specification": document.metadata.get("visual_specification"),
        },
    )
    main_pairs = set(zip(primary, primary[1:]))
    main_nodes = set(primary)
    connections = []
    hidden_edge_ids = []
    for edge in document.edges:
        if (edge.source, edge.target) in main_pairs:
            priority = "primary"
        elif edge.role.value == "feedback" or edge.source in main_nodes or edge.target in main_nodes:
            priority = "secondary"
        else:
            priority = "contextual"
        visible = not (
            priority == "contextual"
            or (edge.role.value in {"supports", "dependency"} and priority != "primary")
        )
        if not visible:
            hidden_edge_ids.append(edge.id)
        connections.append(DesignConnection(
            id=f"connection-{edge.id}", source_component_id=f"component-{edge.source}",
            target_component_id=f"component-{edge.target}", relation=edge.role.value, label=edge.label,
            visual_priority=priority, visible_by_default=visible,
        ))
    document.metadata["overview_hidden_edge_ids"] = hidden_edge_ids
    return VisualDesignDocument(
        source_figure_id=document.id, brief=brief, components=components, connections=connections,
        stage_relations=document.metadata.get("stage_relations", []),
        theme_id=document.metadata.get("theme_id", "journal"),
        template_id=document.metadata.get("template_id", "pipeline-horizontal"),
        metadata={
            "compiler": "autograf.visual-design.v1", "source_node_count": len(document.nodes),
            "visual_specification": document.metadata.get("visual_specification"),
        },
    )


def _derive_main_path(document: FigureDocument) -> list[str]:
    """Find a single evidence-backed narrative spine without flattening branches."""
    order = {node.id: index for index, node in enumerate(document.nodes)}
    outgoing: dict[str, list[tuple[str, int]]] = defaultdict(list)
    indegree = dict.fromkeys(order, 0)
    weights = {
        "data_flow": 4, "sequential": 4, "control_flow": 3,
        "conditional": 2, "dependency": 1, "supports": 1, "parallel": 1,
    }
    for edge in document.edges:
        if edge.role.value == "feedback":
            continue
        outgoing[edge.source].append((edge.target, weights.get(edge.role.value, 1)))
        indegree[edge.target] += 1
    queue = deque(sorted((node_id for node_id, degree in indegree.items() if degree == 0), key=order.get))
    score = dict.fromkeys(order, 0)
    predecessor: dict[str, str] = {}
    visited = []
    while queue:
        source = queue.popleft()
        visited.append(source)
        for target, weight in outgoing[source]:
            candidate = score[source] + weight
            if candidate > score[target]:
                score[target] = candidate
                predecessor[target] = source
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    if not visited:
        return [document.nodes[0].id]
    node_by_id = {node.id: node for node in document.nodes}
    end = max(visited, key=lambda node_id: (
        score[node_id] + (5 if node_by_id[node_id].role == NodeRole.OUTPUT else 0),
        -order[node_id],
    ))
    path = [end]
    while end in predecessor:
        end = predecessor[end]
        path.append(end)
    return list(reversed(path))


def _build_panels(document: FigureDocument) -> tuple[list[DesignPanel], dict[str, str]]:
    panels: list[DesignPanel] = []
    panel_by_group: dict[str, str] = {}
    for index, group in enumerate(document.groups):
        panel_id = f"panel-{group.id}"
        panels.append(DesignPanel(
            id=panel_id, label=group.label, purpose=group.description or group.label,
            reading_order=index,
        ))
        panel_by_group[group.id] = panel_id
    if not panels:
        panels.append(DesignPanel(
            id="panel-main", label="Method", purpose="Primary scientific method overview.", reading_order=0,
        ))
    return panels, panel_by_group


def _component_type(role: NodeRole, label: str) -> str:
    lowered = label.lower()
    if any(term in lowered for term in ("agent", "tool", "feedback")):
        return "agent-loop"
    if role == NodeRole.INPUT or role == NodeRole.DATA:
        return "dataset" if any(term in lowered for term in ("data", "dataset", "sample")) else "input"
    if role == NodeRole.MODEL:
        if any(term in lowered for term in ("transformer", "encoder", "decoder", "network")):
            return "neural-block"
        return "model-block"
    if role == NodeRole.OUTPUT:
        return "output"
    if any(term in lowered for term in ("loss", "objective", "optimizer")):
        return "loss-callout"
    return "process"


def _layout_hint(node_id: str, document: FigureDocument) -> str:
    incoming = [edge for edge in document.edges if edge.target == node_id]
    outgoing = [edge for edge in document.edges if edge.source == node_id]
    if any(edge.role.value == "feedback" for edge in incoming + outgoing):
        return "feedback"
    if len(incoming) > 1 or len(outgoing) > 1:
        return "branch"
    if any(edge.role.value == "dependency" for edge in incoming + outgoing):
        return "detail"
    return "main_path"
