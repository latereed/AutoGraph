"""Uncompressed draw.io/mxGraph XML renderer."""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

from autograf.rendering.common import group_bounds, resolve_geometry
from autograf.routing import RouteEdge, route_edges
from autograf.presets import get_theme
from autograf.schema import FigureDocument, NodeRole


def render_drawio(document: FigureDocument, output: str | Path | None = None) -> str:
    geometry = resolve_geometry(document)
    routes = route_edges(
        {node_id: (item.position.x, item.position.y, item.size.width, item.size.height)
         for node_id, item in geometry.items()},
        [RouteEdge(edge.id, edge.source, edge.target, edge.role.value) for edge in document.edges],
        canvas_width=document.canvas.width, canvas_height=document.canvas.height,
    ).routes
    theme = get_theme(document.metadata.get("theme_id"))
    mxfile = ET.Element("mxfile", {"host": "AutoGraph", "version": "1.0"})
    diagram = ET.SubElement(mxfile, "diagram", {"id": document.id, "name": "Page-1"})
    model = ET.SubElement(diagram, "mxGraphModel", {
        "dx": "1200", "dy": "700", "grid": "1", "gridSize": "10",
        "page": "1", "pageWidth": str(document.canvas.width),
        "pageHeight": str(document.canvas.height), "background": theme.background,
    })
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", {"id": "0"})
    ET.SubElement(root, "mxCell", {"id": "1", "parent": "0"})

    for group in document.groups:
        bounds = group_bounds(document, geometry, group.id)
        if bounds is None:
            continue
        x, y, width, height = bounds
        cell = ET.SubElement(root, "mxCell", {
            "id": f"group-{group.id}", "value": group.label,
            "style": f"rounded=1;whiteSpace=wrap;html=1;verticalAlign=top;align=left;spacing=10;fillColor={theme.group_fill};strokeColor={theme.group_stroke};fontColor={theme.muted_text};",
            "vertex": "1", "parent": "1",
        })
        ET.SubElement(cell, "mxGeometry", {
            "x": str(x), "y": str(y), "width": str(width), "height": str(height), "as": "geometry",
        })

    for node in document.nodes:
        item = geometry[node.id]
        fill, stroke = theme.roles[node.role.value]
        fill = str(node.metadata.get("style_fill", fill))
        stroke = str(node.metadata.get("style_stroke", stroke))
        cell = ET.SubElement(root, "mxCell", {
            "id": f"node-{node.id}", "value": node.label,
            "autografEvidence": ",".join(node.evidence_ids),
            "style": f"rounded=1;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={stroke};strokeWidth=2;fontColor={theme.text};fontSize=14;",
            "vertex": "1", "parent": "1",
        })
        ET.SubElement(cell, "mxGeometry", {
            "x": str(item.position.x), "y": str(item.position.y),
            "width": str(item.size.width), "height": str(item.size.height), "as": "geometry",
        })

    for edge in document.edges:
        semantic_style = _edge_style(edge.role.value, theme.edge)
        cell = ET.SubElement(root, "mxCell", {
            "id": f"edge-{edge.id}", "value": edge.label or "",
            "autografEvidence": ",".join(edge.evidence_ids),
            "style": f"edgeStyle=orthogonalEdgeStyle;rounded=0;orthogonalLoop=1;jettySize=auto;html=1;{semantic_style}",
            "edge": "1", "parent": "1", "source": f"node-{edge.source}", "target": f"node-{edge.target}",
        })
        edge_geometry = ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})
        route = routes.get(edge.id, [])
        if len(route) > 2:
            points = ET.SubElement(edge_geometry, "Array", {"as": "points"})
            for point in route[1:-1]:
                ET.SubElement(points, "mxPoint", {"x": str(point.x), "y": str(point.y)})

    ET.indent(mxfile, space="  ")
    content = ET.tostring(mxfile, encoding="unicode", xml_declaration=True)
    if output is not None:
        Path(output).write_text(content, encoding="utf-8")
    return content


def _edge_style(role: str, default_color: str) -> str:
    if role == "control_flow":
        return "endArrow=open;endFill=0;strokeColor=#34556b;strokeWidth=2;"
    if role == "conditional":
        return "endArrow=block;endFill=0;strokeColor=#9a6a20;strokeWidth=2;dashed=1;dashPattern=3 5;"
    if role == "feedback":
        return "endArrow=open;endFill=0;strokeColor=#a25d69;strokeWidth=2;dashed=1;dashPattern=9 5;"
    if role in {"dependency", "supports"}:
        return "endArrow=oval;endFill=1;strokeColor=#71808c;strokeWidth=1.5;dashed=1;dashPattern=7 6;"
    if role == "parallel":
        return "endArrow=block;endFill=1;strokeColor=#4f8a67;strokeWidth=2;"
    return f"endArrow=block;endFill=1;strokeColor={default_color};strokeWidth=2;"
