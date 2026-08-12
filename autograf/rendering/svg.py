"""Editable SVG renderer for Figure IR."""

from __future__ import annotations

import json
import textwrap
from pathlib import Path
from xml.etree import ElementTree as ET

from autograf.rendering.common import group_bounds, resolve_geometry
from autograf.routing import RouteEdge, route_edges
from autograf.presets import Theme, get_theme
from autograf.schema import FigureDocument, NodeRole, Point

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def _tag(name: str) -> str:
    return f"{{{SVG_NS}}}{name}"


def render_svg(document: FigureDocument, output: str | Path | None = None) -> str:
    geometry = resolve_geometry(document)
    theme = get_theme(document.metadata.get("theme_id"))
    root = ET.Element(_tag("svg"), {
        "width": str(document.canvas.width),
        "height": str(document.canvas.height),
        "viewBox": f"0 0 {document.canvas.width} {document.canvas.height}",
        "role": "img",
        "aria-labelledby": "figure-title figure-description",
    })
    ET.SubElement(root, _tag("title"), {"id": "figure-title"}).text = document.title
    ET.SubElement(root, _tag("desc"), {"id": "figure-description"}).text = (
        f"{document.figure_type.value} with {len(document.nodes)} nodes and "
        f"{len(document.edges)} connections"
    )
    boxes = {
        node_id: (item.position.x, item.position.y, item.size.width, item.size.height)
        for node_id, item in geometry.items()
    }
    hidden_edge_ids = set(document.metadata.get("overview_hidden_edge_ids", []))
    visible_edges = [edge for edge in document.edges if edge.id not in hidden_edge_ids]
    routing = route_edges(
        boxes,
        [RouteEdge(id=edge.id, source=edge.source, target=edge.target, role=edge.role.value)
         for edge in visible_edges],
        canvas_width=document.canvas.width, canvas_height=document.canvas.height,
    )
    ET.SubElement(root, _tag("metadata")).text = json.dumps({
        "schema_version": document.schema_version,
        "figure_id": document.id,
        "evidence": [item.model_dump(mode="json") for item in document.evidence],
        "routing_metrics": routing.metrics.__dict__,
    }, ensure_ascii=False)

    defs = ET.SubElement(root, _tag("defs"))
    _render_markers(defs, theme)

    ET.SubElement(root, _tag("rect"), {
        "width": "100%", "height": "100%", "fill": theme.background,
    })
    _render_groups(root, document, geometry, theme)
    _render_edges(root, document, routing.routes, theme)
    _render_nodes(root, document, geometry, theme)

    ET.indent(root, space="  ")
    content = ET.tostring(root, encoding="unicode", xml_declaration=True)
    if output is not None:
        Path(output).write_text(content, encoding="utf-8")
    return content


def _render_groups(root: ET.Element, document: FigureDocument, geometry: dict,
                   theme: Theme) -> None:
    for group in document.groups:
        bounds = group_bounds(document, geometry, group.id)
        if bounds is None:
            continue
        x, y, width, height = bounds
        element = ET.SubElement(root, _tag("g"), {"id": f"group-{group.id}"})
        ET.SubElement(element, _tag("rect"), {
            "x": str(x), "y": str(y), "width": str(width), "height": str(height),
            "rx": "8", "fill": theme.group_fill, "stroke": theme.group_stroke, "stroke-width": "1",
        })
        ET.SubElement(element, _tag("text"), {
            "x": str(x + 12), "y": str(y + 18), "fill": theme.muted_text,
            "font-family": "Arial, sans-serif", "font-size": "13", "font-weight": "600",
        }).text = group.label


def _render_markers(defs: ET.Element, theme: Theme) -> None:
    specs = {
        "data": ("M0,0 L0,6 L9,3 z", theme.edge, theme.edge),
        "control": ("M0,0 L9,3 L0,6", "none", "#34556b"),
        "conditional": ("M0,0 L9,3 L0,6 z", "#ffffff", "#9a6a20"),
        "feedback": ("M0,0 L9,3 L0,6", "none", "#a25d69"),
        "support": ("M4.5,0 A3,3 0 1,1 4.5,6 A3,3 0 1,1 4.5,0", "#71808c", "#71808c"),
    }
    for marker_id, (path, fill, stroke) in specs.items():
        marker = ET.SubElement(defs, _tag("marker"), {
            "id": f"arrow-{marker_id}", "markerWidth": "10", "markerHeight": "10",
            "refX": "9", "refY": "3", "orient": "auto", "markerUnits": "strokeWidth",
        })
        ET.SubElement(marker, _tag("path"), {
            "d": path, "fill": fill, "stroke": stroke, "stroke-width": "1.2",
        })


def _edge_style(role: str, theme: Theme) -> dict[str, str]:
    if role == "control_flow":
        return {"stroke": "#34556b", "marker": "control", "width": "2"}
    if role == "conditional":
        return {"stroke": "#9a6a20", "marker": "conditional", "width": "1.9", "dash": "3 5"}
    if role == "feedback":
        return {"stroke": "#a25d69", "marker": "feedback", "width": "2.2", "dash": "9 5"}
    if role in {"dependency", "supports"}:
        return {"stroke": "#71808c", "marker": "support", "width": "1.6", "dash": "7 6"}
    if role == "parallel":
        return {"stroke": "#4f8a67", "marker": "data", "width": "2"}
    return {"stroke": theme.edge, "marker": "data", "width": "2.2"}


def _render_edges(root: ET.Element, document: FigureDocument, routes: dict[str, list[Point]],
                  theme: Theme) -> None:
    for edge in document.edges:
        route = routes.get(edge.id)
        if not route:
            continue
        group = ET.SubElement(root, _tag("g"), {
            "id": f"edge-{edge.id}", "data-evidence-ids": " ".join(edge.evidence_ids),
        })
        path_data = " ".join(
            ("M" if point_index == 0 else "L") + f"{point.x},{point.y}"
            for point_index, point in enumerate(route)
        )
        style = _edge_style(edge.role.value, theme)
        ET.SubElement(group, _tag("path"), {
            "d": path_data, "fill": "none", "stroke": theme.background,
            "stroke-width": str(float(style["width"]) + 4), "stroke-linejoin": "round",
        })
        attributes = {
            "d": path_data, "fill": "none", "stroke": style["stroke"],
            "stroke-width": style["width"], "stroke-linejoin": "round",
            "marker-end": f"url(#arrow-{style['marker']})",
        }
        if "dash" in style:
            attributes["stroke-dasharray"] = style["dash"]
        ET.SubElement(group, _tag("path"), attributes)
        if edge.label:
            label_point = _edge_label_point(route)
            x, y = label_point.x, label_point.y - 8
            ET.SubElement(group, _tag("text"), {
                "x": str(x), "y": str(y), "text-anchor": "middle", "fill": theme.text,
                "font-family": "Arial, sans-serif", "font-size": "12",
                "stroke": theme.background, "stroke-width": "4", "paint-order": "stroke",
            }).text = edge.label


def _edge_label_point(route: list[Point]) -> Point:
    segments = list(zip(route, route[1:]))
    start, end = max(
        segments,
        key=lambda pair: (abs(pair[1].x - pair[0].x),
                          abs(pair[1].x - pair[0].x) + abs(pair[1].y - pair[0].y)),
    )
    return Point(x=(start.x + end.x) / 2, y=(start.y + end.y) / 2)


def _render_nodes(root: ET.Element, document: FigureDocument, geometry: dict,
                  theme: Theme) -> None:
    for node in document.nodes:
        item = geometry[node.id]
        fill, stroke = theme.roles[node.role.value]
        fill = str(node.metadata.get("style_fill", fill))
        stroke = str(node.metadata.get("style_stroke", stroke))
        group = ET.SubElement(root, _tag("g"), {
            "id": f"node-{node.id}", "data-role": node.role.value,
            "data-evidence-ids": " ".join(node.evidence_ids),
        })
        ET.SubElement(group, _tag("rect"), {
            "x": str(item.position.x), "y": str(item.position.y),
            "width": str(item.size.width), "height": str(item.size.height),
            "rx": "7", "fill": fill, "stroke": stroke, "stroke-width": "2",
        })
        lines = textwrap.wrap(node.label, width=max(12, int(item.size.width / 9))) or [node.label]
        line_height = 18
        first_y = item.center.y - (len(lines) - 1) * line_height / 2
        text = ET.SubElement(group, _tag("text"), {
            "x": str(item.center.x), "y": str(first_y), "text-anchor": "middle",
            "dominant-baseline": "middle", "fill": theme.text,
            "font-family": "Arial, sans-serif", "font-size": "14", "font-weight": "600",
        })
        for index, line in enumerate(lines):
            tspan = ET.SubElement(text, _tag("tspan"), {
                "x": str(item.center.x), "dy": "0" if index == 0 else str(line_height),
            })
            tspan.text = line
