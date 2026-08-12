"""Built-in layout templates and publication-oriented color themes."""

from __future__ import annotations

from dataclasses import dataclass

from autograf.schema import Canvas, FigureDocument, ReadingDirection, Size


@dataclass(frozen=True)
class Theme:
    id: str
    name: str
    background: str
    group_fill: str
    group_stroke: str
    text: str
    muted_text: str
    edge: str
    roles: dict[str, tuple[str, str]]


THEMES = {
    "journal": Theme(
        "journal", "Journal", "#ffffff", "#f8fafc", "#cbd5e1", "#172033", "#475569", "#45556c",
        {"input": ("#e0f2fe", "#0284c7"), "output": ("#dcfce7", "#16a34a"),
         "model": ("#ede9fe", "#7c3aed"), "data": ("#fef3c7", "#d97706"),
         "decision": ("#fee2e2", "#dc2626"), "process": ("#f1f5f9", "#64748b")},
    ),
    "colorblind": Theme(
        "colorblind", "Colorblind safe", "#ffffff", "#f7f7f7", "#bdbdbd", "#202124", "#4f5357", "#3c4043",
        {"input": ("#d9f0f7", "#0072b2"), "output": ("#e4f3dc", "#009e73"),
         "model": ("#f4e6c2", "#e69f00"), "data": ("#f6e2ea", "#cc79a7"),
         "decision": ("#fde0d2", "#d55e00"), "process": ("#ece8f6", "#6f5aa8")},
    ),
    "monochrome": Theme(
        "monochrome", "Monochrome", "#ffffff", "#fafafa", "#b8b8b8", "#161616", "#555555", "#333333",
        {"input": ("#f2f2f2", "#333333"), "output": ("#e7e7e7", "#111111"),
         "model": ("#dedede", "#222222"), "data": ("#f7f7f7", "#555555"),
         "decision": ("#e3e3e3", "#000000"), "process": ("#ededed", "#444444")},
    ),
}

TEMPLATES = {
    "pipeline-horizontal": {"name": "Horizontal pipeline", "direction": "left_to_right"},
    "pipeline-vertical": {"name": "Vertical pipeline", "direction": "top_to_bottom"},
    "compact-architecture": {"name": "Compact architecture", "direction": "left_to_right"},
    "grouped-swimlanes": {"name": "Grouped swimlanes", "direction": "left_to_right"},
    "hierarchical-architecture": {"name": "Hierarchical architecture", "direction": "left_to_right"},
}


def get_theme(theme_id: str | None) -> Theme:
    key = theme_id or "journal"
    if key not in THEMES:
        raise ValueError(f"unknown theme: {key}")
    return THEMES[key]


def apply_presets(
    document: FigureDocument,
    template_id: str = "pipeline-horizontal",
    theme_id: str = "journal",
) -> FigureDocument:
    if template_id not in TEMPLATES:
        raise ValueError(f"unknown template: {template_id}")
    get_theme(theme_id)
    result = document.model_copy(deep=True)
    node_count = len(result.nodes)
    if template_id == "grouped-swimlanes":
        _coalesce_support_groups(result)
    if template_id == "pipeline-vertical":
        result.canvas = Canvas(width=900, height=1200, reading_direction=ReadingDirection.TOP_TO_BOTTOM)
    elif template_id == "compact-architecture":
        result.canvas = Canvas(
            width=max(1000, 200 + node_count * 276), height=620,
            reading_direction=ReadingDirection.LEFT_TO_RIGHT,
        )
        for node in result.nodes:
            node.size = Size(width=156, height=64)
            node.position = None
    else:
        result.canvas = Canvas(width=1200, height=700, reading_direction=ReadingDirection.LEFT_TO_RIGHT)
    for node in result.nodes:
        node.position = None
    result.metadata["template_id"] = template_id
    result.metadata["theme_id"] = theme_id
    from autograf.layout import resolve_positions
    positions = resolve_positions(result)
    margin = result.canvas.margin
    width = max(800.0, max(
        positions[node.id].x + node.size.width + margin for node in result.nodes
    ))
    height = max(520.0, max(
        positions[node.id].y + node.size.height + margin for node in result.nodes
    ))
    result.canvas = Canvas(
        width=width, height=height,
        reading_direction=result.canvas.reading_direction, margin=margin,
    )
    return result


def recommend_template(document: FigureDocument, selected: str) -> str:
    """Apply a readability guard when an AI-selected template is too simple."""
    if len(document.groups) >= 2 and len(document.nodes) >= 10:
        return "grouped-swimlanes"
    if document.figure_type.value == "model_architecture" and len(document.nodes) >= 7:
        return "hierarchical-architecture"
    return selected


def _coalesce_support_groups(document: FigureDocument) -> None:
    group_by_id = {group.id: group for group in document.groups}
    nodes_by_group = {
        group.id: [node for node in document.nodes if node.group_id == group.id]
        for group in document.groups
    }
    node_by_id = {node.id: node for node in document.nodes}
    absorbed: list[dict[str, str]] = []
    for group_id, members in nodes_by_group.items():
        group = group_by_id[group_id]
        if len(members) > 3 or not any(
            term in f"{group.id} {group.label}".lower()
            for term in ("implementation", "support", "repository")
        ):
            continue
        member_ids = {node.id for node in members}
        neighbor_groups: list[str] = []
        for edge in document.edges:
            other_id = None
            if edge.source in member_ids and edge.target not in member_ids:
                other_id = edge.target
            elif edge.target in member_ids and edge.source not in member_ids:
                other_id = edge.source
            if other_id and node_by_id[other_id].group_id:
                neighbor_groups.append(node_by_id[other_id].group_id)
        candidates = set(neighbor_groups)
        if len(candidates) != 1:
            continue
        target_group = candidates.pop()
        for node in members:
            node.metadata["semantic_group_id"] = group_id
            node.group_id = target_group
        absorbed.append({"group_id": group_id, "lane_id": target_group})
    if absorbed:
        document.metadata["layout_group_absorptions"] = absorbed


def preset_catalog() -> dict:
    return {
        "templates": [{"id": key, **value} for key, value in TEMPLATES.items()],
        "themes": [{"id": theme.id, "name": theme.name,
                    "swatches": [pair[1] for pair in theme.roles.values()][:4]}
                   for theme in THEMES.values()],
    }
