"""End-to-end rule or AI-assisted repository generation pipeline."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from autograf.alignment import align_paper_and_code
from autograf.design import (
    HtmlDrawingProvider, LocalReferenceRetriever, SketchUnderstandingProvider, VisualSketchProvider,
    VisualDesignDocument, build_visual_design, build_visual_sketch_prompt, render_html,
    validate_sketch_layout,
)
from autograf.evidence import build_code_evidence
from autograf.paper import build_paper_evidence, extract_paper
from autograf.planning import plan_repository_figure
from autograf.planning.ai import PlanningProvider, plan_joint_figure
from autograf.presets import apply_presets, recommend_template
from autograf.rendering import render_drawio, render_svg
from autograf.repository import scan_repository
from autograf.schema import FigureDocument, Point, Size
from autograf.validation import validate_scientific_structure
from autograf.refinement.models import ProviderCallAudit


@dataclass(frozen=True)
class GenerationResult:
    output_dir: Path
    repository_index: Path
    evidence: Path
    figure_ir: Path
    svg: Path
    drawio: Path
    validation_report: Path
    paper_index: Path | None = None
    alignment_report: Path | None = None
    paper_map: Path | None = None
    repository_map: Path | None = None
    code_context: Path | None = None
    visual_design: Path | None = None
    visual_prompt: Path | None = None
    reference_search: Path | None = None
    visual_sketch: Path | None = None
    sketch_layout: Path | None = None
    html: Path | None = None
    drawer_audit: Path | None = None
    provider_call: ProviderCallAudit | None = None
    planning_source: str = "rules"
    fallback_reason: str | None = None


def generate_from_repository(
    root: str | Path,
    output_dir: str | Path,
    progress: Callable[[str], None] | None = None,
    paper_path: str | Path | None = None,
    template_id: str = "pipeline-horizontal",
    theme_id: str = "journal",
    planning_mode: str = "rules",
    planning_provider: PlanningProvider | None = None,
    target_figure_type: str | None = None,
    sketch_path: str | Path | None = None,
    reference_root: str | Path | None = None,
    visual_sketch_provider: VisualSketchProvider | None = None,
    sketch_understanding_provider: SketchUnderstandingProvider | None = None,
    html_drawing_provider: HtmlDrawingProvider | None = None,
    html_screenshot_renderer: object | None = None,
    drawer_review_rounds: int = 2,
    resume: bool = False,
) -> GenerationResult:
    if planning_mode not in {"rules", "ai", "auto"}:
        raise ValueError("planning_mode must be 'rules', 'ai', or 'auto'")
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    reference_paths = _reference_image_paths(reference_root)
    cached_plan = _load_planning_checkpoint(destination) if resume else None
    index = None
    paper = None
    alignment = None
    full_evidence = []
    provider_call = None
    fallback_reason = None
    if cached_plan is not None:
        _progress(progress, "resuming_planning")
        document, visual_design = cached_plan
        planning_source = str(document.metadata.get("planning_source", "checkpoint"))
        fallback_reason = document.metadata.get("planning_fallback_reason")
    else:
        _progress(progress, "scanning")
        index = scan_repository(root)
        _progress(progress, "planning")
        catalog = build_code_evidence(index)
        baseline = plan_repository_figure(index, catalog)
        document = baseline
        if paper_path is not None:
            _progress(progress, "extracting_paper")
            paper = extract_paper(paper_path)
            _progress(progress, "aligning")
            if planning_mode == "rules":
                document, alignment = align_paper_and_code(document, paper)
        full_evidence = [*catalog.records, *(build_paper_evidence(paper) if paper else [])]
        planning_source = "rules"
        selected_template = template_id
        selected_theme = theme_id
        if planning_mode in {"ai", "auto"}:
            if planning_provider is None:
                if planning_mode == "ai":
                    raise ValueError("AI planning requires a configured planning provider")
                fallback_reason = "No AI planning provider is configured"
            else:
                _progress(progress, "ai_planning")
                try:
                    document, joint_plan = plan_joint_figure(
                        index, full_evidence, baseline, paper, planning_provider,
                        preferred_figure_type=target_figure_type,
                        preferred_template_id=None if template_id == "auto" else template_id,
                        preferred_theme_id=None if theme_id == "auto" else theme_id,
                        sketch_path=sketch_path, reference_paths=reference_paths,
                        progress=progress,
                    )
                    provider_call = planning_provider.last_call
                    planning_source = "ai_joint"
                    if template_id == "auto":
                        selected_template = recommend_template(document, joint_plan.template_id)
                        if selected_template != joint_plan.template_id:
                            document.metadata["layout_template_override"] = {
                                "from": joint_plan.template_id, "to": selected_template,
                                "reason": "Complex grouped figures require lane-aware layout.",
                            }
                    else:
                        selected_template = template_id
                    selected_theme = joint_plan.theme_id if theme_id == "auto" else theme_id
                    alignment = joint_plan
                except Exception as exc:
                    provider_call = planning_provider.last_call
                    if planning_mode == "ai":
                        raise
                    symbol_count = sum(len(module.symbols) for module in index.modules)
                    if (len(index.modules) > 10 or symbol_count > 80
                            or (paper is not None and len(paper.method_claims) > 30)):
                        raise RuntimeError(
                            "AI planning failed and rule fallback is disabled for this complex project; "
                            "retry AI planning or use rules explicitly"
                        ) from exc
                    fallback_reason = f"{type(exc).__name__}: {exc}"[:500]
                    document = baseline
                    if paper is not None:
                        document, alignment = align_paper_and_code(document, paper)
        if selected_template == "auto":
            selected_template = "pipeline-horizontal"
        if selected_theme == "auto":
            selected_theme = "journal"
        document.metadata["planning_mode_requested"] = planning_mode
        document.metadata["planning_source"] = planning_source
        document.metadata["visual_design_available"] = True
        if fallback_reason:
            document.metadata["planning_fallback_reason"] = fallback_reason
        _progress(progress, "styling")
        document = apply_presets(document, selected_template, selected_theme)
        visual_design = None
    report = validate_scientific_structure(document)

    paths = GenerationResult(
        output_dir=destination,
        repository_index=destination / "repository-index.json",
        evidence=destination / "evidence.json",
        figure_ir=destination / "figure-ir.json",
        svg=destination / "figure.svg",
        drawio=destination / "figure.drawio",
        validation_report=destination / "validation-report.json",
        paper_index=(destination / "paper-index.json") if paper_path is not None else None,
        alignment_report=(destination / "alignment-report.json")
        if alignment is not None or (destination / "alignment-report.json").is_file() else None,
        paper_map=(destination / "paper-map.json") if document.metadata.get("paper_map") else None,
        repository_map=(destination / "repository-map.json") if document.metadata.get("repository_map") else None,
        code_context=(destination / "code-context-selection.json")
        if document.metadata.get("code_context_selection") else None,
        visual_design=destination / "visual-design.json",
        visual_prompt=destination / "visual-sketch-prompt.txt",
        reference_search=destination / "reference-search.json",
        visual_sketch=(destination / "visual-sketch.png")
        if visual_sketch_provider is not None or sketch_path else None,
        sketch_layout=(destination / "sketch-layout.json") if sketch_understanding_provider else None,
        html=destination / "figure.html",
        drawer_audit=(destination / "drawer-audit.json") if html_drawing_provider else None,
        provider_call=provider_call, planning_source=planning_source,
        fallback_reason=fallback_reason,
    )
    _progress(progress, "rendering")
    if index is not None:
        paths.repository_index.write_text(index.model_dump_json(indent=2), encoding="utf-8")
        paths.evidence.write_text(json.dumps({
            "schema_version": "1.0", "repository_root": index.root,
            "items": [item.model_dump(mode="json") for item in full_evidence],
        }, indent=2), encoding="utf-8")
    paths.figure_ir.write_text(document.model_dump_json(indent=2), encoding="utf-8")
    if visual_design is None:
        visual_design = build_visual_design(document)
    # Refresh the local reference catalog even when a resumable checkpoint was loaded.
    references = LocalReferenceRetriever().search(reference_root, visual_design) if reference_root else None
    if references is not None:
        visual_design.brief.references = references.references
    if references is not None or not paths.reference_search.is_file():
        paths.reference_search.write_text(
            (references.model_dump_json(indent=2)
             if references is not None else '{"references":[],"query_terms":[]}'),
            encoding="utf-8",
        )
    sketch_layout = None
    constraint_inputs = [
        *(([(Path(sketch_path), "user_sketch_hard")]) if sketch_path else []),
        *((path, "reference_figure_soft") for path in reference_paths),
    ]
    if sketch_understanding_provider is not None and paths.sketch_layout is not None and constraint_inputs:
        _progress(progress, "analyzing_visual_constraints")
        if resume and paths.sketch_layout.is_file():
            from autograf.design import SketchLayout
            sketch_layout = validate_sketch_layout(
                SketchLayout.model_validate_json(paths.sketch_layout.read_text(encoding="utf-8")),
                visual_design,
            )
        else:
            analyze_inputs = getattr(sketch_understanding_provider, "analyze_inputs", None)
            if callable(analyze_inputs):
                candidate_layout = analyze_inputs(constraint_inputs, visual_design)
            else:
                candidate_layout = sketch_understanding_provider.analyze(
                    constraint_inputs[0][0], visual_design,
                )
            sketch_layout = validate_sketch_layout(candidate_layout, visual_design)
        paths.sketch_layout.write_text(sketch_layout.model_dump_json(indent=2), encoding="utf-8")
        visual_design.metadata["visual_constraints"] = sketch_layout.model_dump(mode="json")
        visual_design.brief.constraints["visual_constraints"] = sketch_layout.model_dump(mode="json")
        document.metadata["visual_constraints"] = sketch_layout.model_dump(mode="json")
        _apply_sketch_layout(document, visual_design, sketch_layout)
    paths.visual_design.write_text(visual_design.model_dump_json(indent=2), encoding="utf-8")
    visual_prompt = build_visual_sketch_prompt(visual_design, visual_design.brief.references)
    paths.visual_prompt.write_text(visual_prompt, encoding="utf-8")
    drawer_sketch_path = Path(sketch_path) if sketch_path else None
    if sketch_path and paths.visual_sketch is not None:
        source_sketch = Path(sketch_path)
        if source_sketch.suffix.lower() == ".png" and not paths.visual_sketch.is_file():
            shutil.copy2(source_sketch, paths.visual_sketch)
        document.metadata["user_sketch_used_as_drawing_target"] = True
    elif visual_sketch_provider is not None and paths.visual_sketch is not None:
        if not (resume and paths.visual_sketch.is_file()):
            _progress(progress, "generating_sketch")
            visual_sketch_provider.generate(
                visual_prompt, paths.visual_sketch, visual_design.brief.references,
                document.metadata.get("visual_specification"),
            )
        if paths.visual_sketch.is_file():
            drawer_sketch_path = paths.visual_sketch
        if sketch_layout is not None:
            document.metadata["sketch_guidance_applied"] = True
            document.metadata["visual_sketch_model"] = getattr(visual_sketch_provider, "model", None)
        else:
            document.metadata["visual_sketch_generated"] = True
    draft_html = render_html(document, visual_design, sketch_layout)
    if html_drawing_provider is not None:
        drawing_inputs: list[tuple[Path, str]] = []
        if drawer_sketch_path is not None and drawer_sketch_path.is_file():
            drawing_inputs.append((
                drawer_sketch_path,
                "drawing_target_hard" if sketch_path else "generated_draft_target",
            ))
        drawing_inputs.extend((path, "reference_figure_soft") for path in reference_paths)
        if not (resume and paths.html.is_file()):
            try:
                _progress(progress, "drawing_html")
                draw_with_inputs = getattr(html_drawing_provider, "draw_with_inputs", None)
                if callable(draw_with_inputs):
                    drawn_html = draw_with_inputs(
                        document, visual_design, sketch_layout, draft_html, drawing_inputs,
                    )
                else:
                    drawn_html = html_drawing_provider.draw(
                        document, visual_design, sketch_layout, draft_html,
                        drawer_sketch_path
                        if drawer_sketch_path and drawer_sketch_path.is_file() else None,
                    )
                paths.html.write_text(drawn_html, encoding="utf-8")
                (destination / "drawer-pass-0.html").write_text(
                    drawn_html, encoding="utf-8",
                )
                _run_drawer_feedback(
                    html_drawing_provider, html_screenshot_renderer,
                    document, visual_design, paths.html, drawing_inputs,
                    destination, progress, drawer_review_rounds,
                )
            finally:
                raw_html = getattr(html_drawing_provider, "last_raw_html", None)
                if raw_html:
                    (destination / "drawer-response.html").write_text(raw_html, encoding="utf-8")
                rationale = getattr(html_drawing_provider, "last_rationale", None)
                if rationale:
                    (destination / "drawer-rationale.txt").write_text(rationale, encoding="utf-8")
                if paths.drawer_audit is not None and html_drawing_provider.last_call is not None:
                    paths.drawer_audit.write_text(
                        html_drawing_provider.last_call.model_dump_json(indent=2), encoding="utf-8",
                    )
    else:
        paths.html.write_text(draft_html, encoding="utf-8")
    # Visual planning may have projected sketch placements into Figure IR.
    paths.figure_ir.write_text(document.model_dump_json(indent=2), encoding="utf-8")
    if paths.paper_map is not None:
        paths.paper_map.write_text(json.dumps(document.metadata["paper_map"], indent=2), encoding="utf-8")
    if paths.repository_map is not None:
        paths.repository_map.write_text(json.dumps(document.metadata["repository_map"], indent=2), encoding="utf-8")
    if paths.code_context is not None:
        paths.code_context.write_text(
            json.dumps(document.metadata["code_context_selection"], indent=2), encoding="utf-8",
        )
    render_svg(document, paths.svg)
    render_drawio(document, paths.drawio)
    paths.validation_report.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    if paper is not None and paths.paper_index is not None:
        paths.paper_index.write_text(paper.model_dump_json(indent=2), encoding="utf-8")
    if alignment is not None and paths.alignment_report is not None:
        paths.alignment_report.write_text(alignment.model_dump_json(indent=2), encoding="utf-8")
    return paths


def _apply_sketch_layout(document, visual_design, sketch_layout) -> None:
    """Project AI composition boxes back into Figure IR for every renderer."""
    placements = {item.component_id: item for item in sketch_layout.components}
    node_by_id = {node.id: node for node in document.nodes}
    for component in visual_design.components:
        placement = placements.get(component.id)
        if placement is None:
            continue
        x = placement.x * document.canvas.width
        y = placement.y * document.canvas.height
        width = placement.width * document.canvas.width
        height = placement.height * document.canvas.height
        for node_id in component.source_node_ids:
            node = node_by_id.get(node_id)
            if node is not None:
                node.position = Point(x=x, y=y)
                node.size = Size(width=max(node.size.width, width), height=max(node.size.height, height))


def _run_drawer_feedback(
    provider, renderer, document, visual_design, html_path: Path,
    target_inputs: list[tuple[Path, str]], destination: Path,
    progress: Callable[[str], None] | None, rounds: int,
) -> None:
    review = getattr(provider, "review", None)
    review_with_inputs = getattr(provider, "review_with_inputs", None)
    render = getattr(renderer, "render", None)
    if (not target_inputs or not callable(render)
            or (not callable(review) and not callable(review_with_inputs)) or rounds <= 0):
        return
    specification = document.metadata.get("visual_specification", {})
    width = int(specification.get("canvas_width", document.canvas.width))
    height = int(specification.get("canvas_height", document.canvas.height))
    report = {"requested_rounds": min(rounds, 3), "completed_rounds": 0, "passes": []}
    try:
        screenshot = render(html_path, destination / "drawer-pass-0.png", width, height)
    except Exception as exc:
        report["warning"] = f"Initial screenshot failed: {type(exc).__name__}: {exc}"[:800]
        (destination / "drawer-review.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8",
        )
        return
    for iteration in range(1, min(rounds, 3) + 1):
        _progress(progress, "drawer_reviewing")
        current_html = html_path.read_text(encoding="utf-8")
        try:
            if callable(review_with_inputs):
                revised = review_with_inputs(
                    document, visual_design, target_inputs, screenshot,
                    current_html, iteration,
                )
            else:
                revised = review(
                    document, visual_design, target_inputs[0][0], screenshot,
                    current_html, iteration,
                )
            pass_html = destination / f"drawer-pass-{iteration}.html"
            pass_html.write_text(revised, encoding="utf-8")
            pass_png = destination / f"drawer-pass-{iteration}.png"
            screenshot = render(pass_html, pass_png, width, height)
            html_path.write_text(revised, encoding="utf-8")
            report["completed_rounds"] = iteration
            report["passes"].append({
                "iteration": iteration,
                "html": pass_html.name,
                "screenshot": pass_png.name,
            })
        except Exception as exc:
            report["warning"] = (
                f"Review pass {iteration} was rejected; kept the previous valid HTML: "
                f"{type(exc).__name__}: {exc}"
            )[:800]
            break
    (destination / "drawer-review.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8",
    )


def _load_planning_checkpoint(destination: Path) -> tuple[FigureDocument, VisualDesignDocument] | None:
    figure_path = destination / "figure-ir.json"
    design_path = destination / "visual-design.json"
    if not figure_path.is_file() or not design_path.is_file():
        return None
    try:
        return (
            FigureDocument.model_validate_json(figure_path.read_text(encoding="utf-8")),
            VisualDesignDocument.model_validate_json(design_path.read_text(encoding="utf-8")),
        )
    except (OSError, ValueError):
        return None


def _progress(callback: Callable[[str], None] | None, status: str) -> None:
    if callback is not None:
        callback(status)


def _reference_image_paths(root: str | Path | None, limit: int = 4) -> list[Path]:
    if root is None:
        return []
    path = Path(root)
    if not path.is_dir():
        return []
    extensions = {".png", ".jpg", ".jpeg", ".webp"}
    return sorted(
        (item.resolve() for item in path.rglob("*") if item.suffix.lower() in extensions),
        key=lambda item: item.as_posix().lower(),
    )[:limit]
