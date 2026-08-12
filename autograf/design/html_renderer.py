"""Self-contained HTML/CSS/SVG renderer for publication-style visual designs."""

from __future__ import annotations

import html
import json
import math
from pathlib import Path

from autograf.design.models import DesignComponent, VisualDesignDocument
from autograf.design.sketch import SketchLayout
from autograf.routing import RouteEdge, route_edges
from autograf.schema import FigureDocument

CANVAS_WIDTH = 1600
CANVAS_HEIGHT = 900


def render_html(
    figure: FigureDocument, design: VisualDesignDocument,
    layout: SketchLayout | None = None, output: str | Path | None = None,
) -> str:
    visual_specification = design.metadata.get("visual_specification") or {}
    canvas_width = int(visual_specification.get("canvas_width", CANVAS_WIDTH))
    canvas_height = int(visual_specification.get("canvas_height", CANVAS_HEIGHT))
    panels, components = _resolve_boxes(
        design, layout, canvas_width, canvas_height, visual_specification,
    )
    routing = route_edges(
        components,
        [RouteEdge(
            id=connection.id, source=connection.source_component_id,
            target=connection.target_component_id, role=connection.relation,
        ) for connection in design.connections if connection.visible_by_default],
        canvas_width=canvas_width, canvas_height=canvas_height,
    )
    paths = []
    for connection in design.connections:
        if not connection.visible_by_default:
            continue
        route = routing.routes.get(connection.id)
        if not route:
            continue
        path_data = " ".join(
            ("M" if index == 0 else "L") + f" {point.x:.1f} {point.y:.1f}"
            for index, point in enumerate(route)
        )
        relation = html.escape(connection.relation)
        label = ""
        if connection.label:
            point = _edge_label_point(route)
            label = (
                f'<text class="edge-label" x="{point.x:.1f}" y="{point.y - 7:.1f}">'
                f'{html.escape(connection.label)}</text>'
            )
        paths.append(
            f'<g class="edge edge-{relation}"><path class="edge-halo" d="{path_data}"/>'
            f'<path class="edge-line" d="{path_data}" marker-end="url(#arrow-{_marker_name(connection.relation)})"/>{label}</g>'
        )
    panel_html = "".join(
        f'<section class="panel" style="left:{box[0]}px;top:{box[1]}px;width:{box[2]}px;height:{box[3]}px">'
        f'<header><span>{chr(97 + index)}</span><strong>{html.escape(panel.label)}</strong></header></section>'
        for index, panel in enumerate(design.brief.panels)
        if (box := panels.get(panel.id))
    )
    component_html = "".join(
        _render_component(component, components[component.id])
        for component in design.components if component.id in components
    )
    metadata = json.dumps({
        "figure_id": figure.id,
        "visual_design_schema": design.schema_version,
        "source_evidence_ids": [item.id for item in figure.evidence],
        "routing_metrics": routing.metrics.__dict__,
    }, ensure_ascii=False).replace("</", "<\\/")
    content = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(figure.title)}</title><style>
:root{{--ink:#17212b;--muted:#66727f;--line:#637383;--paper:#fff;--panel:#f7f9fb;--blue:#dcecf5;--blue2:#4f8fae;--green:#e4f0e8;--green2:#4f8a67;--rose:#f5e6e9;--rose2:#a25d69;--gold:#f5edcf;--gold2:#9a7b20}}
*{{box-sizing:border-box}}html,body{{margin:0;background:#eef1f4;color:var(--ink);font-family:Arial,Helvetica,sans-serif}}
body{{padding:24px}}.figure{{position:relative;width:{canvas_width}px;height:{canvas_height}px;margin:auto;background:var(--paper);overflow:hidden;box-shadow:0 2px 18px #00000014}}
.figure-title{{position:absolute;left:48px;top:27px;font-size:24px;font-weight:700;letter-spacing:0;z-index:5}}
.panel{{position:absolute;background:var(--panel);border:1px solid #cfd7df;border-radius:6px;z-index:1}}
.panel header{{display:flex;align-items:center;gap:10px;height:42px;padding:0 14px;border-bottom:1px solid #d8dfe5;font-size:16px}}
.panel header span{{display:grid;place-items:center;width:24px;height:24px;border-radius:50%;background:#263746;color:#fff;font-weight:700;text-transform:uppercase}}
.component{{position:absolute;z-index:3;border:1.5px solid #70808d;border-radius:6px;background:#fff;padding:12px 14px;display:flex;align-items:center;gap:12px;overflow:hidden}}
.component.primary{{border-width:2.5px;box-shadow:0 2px 7px #00000012}}.component.supporting{{opacity:.84}}
.component .glyph{{flex:0 0 40px;height:40px;border-radius:5px;display:grid;place-items:center;font-size:17px;font-weight:700}}
.component .copy{{min-width:0}}.component strong{{display:block;font-size:16px;line-height:1.15;overflow-wrap:anywhere}}
.component small{{display:block;margin-top:5px;color:var(--muted);font-size:11px;text-transform:uppercase}}
.dataset,.input{{background:#f6fbfd}}.dataset .glyph,.input .glyph{{background:var(--blue);color:#285d78}}
.neural-block,.model-block{{background:#f7fbf8}}.neural-block .glyph,.model-block .glyph{{background:var(--green);color:#35644a}}
.agent-loop{{background:#fff9fa}}.agent-loop .glyph{{background:var(--rose);color:#7d4350}}
.loss-callout{{background:#fffdf5}}.loss-callout .glyph{{background:var(--gold);color:#775f18}}
.output .glyph{{background:#e9e8f3;color:#544e7a}}.process .glyph{{background:#edf0f3;color:#53606b}}
.connections{{position:absolute;inset:0;width:100%;height:100%;z-index:2;pointer-events:none}}
.connections path{{fill:none;stroke-linejoin:round;stroke-linecap:round}}
.edge-line{{stroke:var(--line);stroke-width:2.2}}.edge-halo{{stroke:#fff;stroke-width:6.2}}
.edge-control_flow .edge-line{{stroke:#34556b;stroke-width:2}}
.edge-conditional .edge-line{{stroke:#9a6a20;stroke-width:1.9;stroke-dasharray:3 5}}
.edge-feedback .edge-line{{stroke:#a25d69;stroke-width:2.2;stroke-dasharray:9 5}}
.edge-dependency .edge-line,.edge-supports .edge-line{{stroke:#71808c;stroke-width:1.6;stroke-dasharray:7 6}}
.edge-parallel .edge-line{{stroke:#4f8a67;stroke-width:2}}
.edge-label{{font-size:11px;text-anchor:middle;fill:var(--ink);stroke:#fff;stroke-width:4;paint-order:stroke}}
.caption{{position:absolute;left:48px;right:48px;bottom:21px;color:var(--muted);font-size:12px;z-index:5}}
@media print{{html,body{{background:#fff;padding:0}}.figure{{box-shadow:none}}}}
</style></head><body><main class="figure" role="img" aria-label="{html.escape(figure.title)}">
<h1 class="figure-title">{html.escape(figure.title)}</h1>{panel_html}
<svg class="connections" viewBox="0 0 {canvas_width} {canvas_height}" aria-hidden="true"><defs>{_marker_defs()}</defs>{''.join(paths)}</svg>
{component_html}<div class="caption">Generated from evidence-grounded Figure IR. Layout may be edited without changing scientific provenance.</div>
<script type="application/json" id="autograf-metadata">{metadata}</script></main></body></html>"""
    if output is not None:
        Path(output).write_text(content, encoding="utf-8")
    return content


def _render_component(component: DesignComponent, box: tuple[float, float, float, float]) -> str:
    glyphs = {"dataset": "DATA", "input": "IN", "neural-block": "NN", "model-block": "M",
              "agent-loop": "AI", "loss-callout": "L", "output": "OUT", "process": "STEP"}
    glyph = glyphs.get(component.component_type, "FIG")
    return (
        f'<article class="component {html.escape(component.component_type)} {component.visual_importance}" '
        f'style="left:{box[0]:.1f}px;top:{box[1]:.1f}px;width:{box[2]:.1f}px;height:{box[3]:.1f}px" '
        f'data-source-nodes="{html.escape(" ".join(component.source_node_ids))}">'
        f'<div class="glyph">{glyph}</div><div class="copy"><strong>{html.escape(component.label)}</strong>'
        f'<small>{html.escape(component.component_type.replace("-", " "))}</small></div></article>'
    )


def _resolve_boxes(
    design: VisualDesignDocument, layout: SketchLayout | None,
    canvas_width: int = CANVAS_WIDTH, canvas_height: int = CANVAS_HEIGHT,
    visual_specification: dict | None = None,
):
    if layout is not None:
        panels = {
            item.panel_id: _normalized_box(item.x, item.y, item.width, item.height, canvas_width, canvas_height)
            for item in layout.panels
        }
        components = {
            item.component_id: _normalized_box(item.x, item.y, item.width, item.height, canvas_width, canvas_height)
            for item in layout.components
        }
    else:
        panels, components = {}, {}
    visual_specification = visual_specification or {}
    panel_count = len(design.brief.panels)
    planned_columns = int(visual_specification.get("panel_columns", min(3, max(1, panel_count))))
    columns = min(planned_columns, max(1, panel_count))
    rows = math.ceil(panel_count / columns)
    gap, left, top = 24, 48, 78
    usable_width, usable_height = canvas_width - 96, canvas_height - 140
    panel_width = (usable_width - gap * (columns - 1)) / columns
    panel_height = (usable_height - gap * (rows - 1)) / rows
    for index, panel in enumerate(design.brief.panels):
        panels.setdefault(panel.id, (
            left + (index % columns) * (panel_width + gap),
            top + (index // columns) * (panel_height + gap), panel_width, panel_height,
        ))
    for panel in design.brief.panels:
        members = [item for item in design.components if item.panel_id == panel.id]
        px, py, pw, ph = panels[panel.id]
        planned_members = int(visual_specification.get("max_components_per_row", 3))
        member_columns = min(planned_members, max(1, len(members)))
        member_rows = math.ceil(len(members) / member_columns)
        card_gap, inner_x, inner_y = 22, px + 24, py + 64
        card_width = (pw - 48 - card_gap * (member_columns - 1)) / member_columns
        card_height = min(112, (ph - 88 - card_gap * max(0, member_rows - 1)) / max(1, member_rows))
        for index, component in enumerate(members):
            components.setdefault(component.id, (
                inner_x + (index % member_columns) * (card_width + card_gap),
                inner_y + (index // member_columns) * (card_height + card_gap), card_width, card_height,
            ))
    return panels, components


def _normalized_box(
    x: float, y: float, width: float, height: float,
    canvas_width: int, canvas_height: int,
):
    return (x * canvas_width, y * canvas_height, width * canvas_width, height * canvas_height)


def _marker_name(role: str) -> str:
    if role == "control_flow":
        return "control"
    if role == "conditional":
        return "conditional"
    if role == "feedback":
        return "feedback"
    if role in {"dependency", "supports"}:
        return "support"
    return "data"


def _marker_defs() -> str:
    return """<marker id="arrow-data" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto"><path d="M0,0 L10,4 L0,8 z" fill="#637383"/></marker>
<marker id="arrow-control" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto"><path d="M0,0 L10,4 L0,8" fill="none" stroke="#34556b" stroke-width="1.4"/></marker>
<marker id="arrow-conditional" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto"><path d="M0,0 L10,4 L0,8 z" fill="#fff" stroke="#9a6a20"/></marker>
<marker id="arrow-feedback" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto"><path d="M0,0 L10,4 L0,8" fill="none" stroke="#a25d69" stroke-width="1.4"/></marker>
<marker id="arrow-support" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto"><circle cx="4.5" cy="4.5" r="3" fill="#71808c"/></marker>"""


def _edge_label_point(route: list):
    start, end = max(
        zip(route, route[1:]),
        key=lambda pair: abs(pair[1].x - pair[0].x) + abs(pair[1].y - pair[0].y),
    )
    return type(start)(x=(start.x + end.x) / 2, y=(start.y + end.y) / 2)
