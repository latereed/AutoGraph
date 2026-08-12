"""Compact, schema-bound prompt for joint paper and repository planning."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from autograf.paper import PaperDocument
from autograf.planning.ai.context import CodeContextSelection, PaperMap, RepositoryMap
from autograf.planning.ai.models import JointFigurePlan
from autograf.repository import RepositoryIndex
from autograf.schema import EvidenceRef, FigureDocument


SYSTEM_INSTRUCTION = """You are the scientific-method planner for AutoGraph.
Create the first renderer-independent Figure IR plan by jointly reasoning over a
paper and its repository. Use semantic meaning, call relationships, docstrings,
and method context; do not rely on simple word overlap. Summarize the method into
a compact, domain-appropriate ordered stage taxonomy. The familiar input,
preprocessing, model, training, inference, and output stages are examples only,
not a required or exhaustive schema; add domain-specific stages when evidence requires them.

Return only a JointFigurePlan matching the supplied JSON Schema. Every node must
cite supplied evidence IDs. Cite paper evidence only for paper claims and code
evidence only for implementation facts. Never invent evidence, symbols, modules,
or scientific components. Report material paper/code omissions, contradictions,
and implementation differences as inconsistencies instead of silently resolving
them. Choose the figure type, template, grouping, and visual hierarchy that best
communicate the method, while honoring explicit user preferences. The rule draft
is a fallible baseline, not a required structure. As the visual planner, choose
the expected canvas width, height, aspect ratio, supported image-sketch size,
panel columns, component density, reading direction, panel arrangement, and
feedback-routing strategy from the actual method structure. Do not apply a fixed
single-row, two-tier, swimlane, or double-column default. Keep labels
publication-ready and descriptions precise."""


class PlanningPrompt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    system: str
    user: str
    response_schema: dict
    sketch_path: str | None = None
    image_paths: list[str] = Field(default_factory=list, max_length=12)
    image_roles: list[str] = Field(default_factory=list, max_length=12)
    evidence_aliases: dict[str, str] = Field(default_factory=dict)


def build_planning_prompt(
    index: RepositoryIndex,
    evidence: list[EvidenceRef],
    baseline: FigureDocument,
    paper: PaperDocument | None,
    *,
    preferred_figure_type: str | None = None,
    preferred_template_id: str | None = None,
    preferred_theme_id: str | None = None,
    sketch_path: str | Path | None = None,
    reference_paths: list[str | Path] | None = None,
    paper_map: PaperMap | None = None,
    repository_map: RepositoryMap | None = None,
    code_context: CodeContextSelection | None = None,
) -> PlanningPrompt:
    symbol_evidence = {
        (item.path, item.symbol): item.id for item in evidence
        if item.type.value == "code" and item.path and item.symbol and item.quote
        and not item.quote.startswith("calls ")
    }
    call_evidence = {
        (item.path, item.line_start, (item.quote or "").split(" assigned to ", 1)[0][6:]): item.id
        for item in evidence
        if item.type.value == "code" and item.path and item.line_start
        and (item.quote or "").startswith("calls ")
    }
    selected_call_keys = _select_calls(index, call_evidence)
    selected_symbol_keys = _select_symbols(index, selected_call_keys)
    if code_context is not None:
        allowed_code_ids = set(code_context.selected_evidence_ids)
        selected_call_keys = {
            key for key in selected_call_keys if call_evidence.get(key) in allowed_code_ids
        }
        selected_symbol_keys = {
            key for key in selected_symbol_keys if symbol_evidence.get(key) in allowed_code_ids
        }
    selected_paper_ids = (
        {item.evidence_id for item in paper_map.items} if paper_map is not None else None
    )
    selected_evidence_ids = {
        *(symbol_evidence[key] for key in selected_symbol_keys if key in symbol_evidence),
        *(call_evidence[key] for key in selected_call_keys if key in call_evidence),
        *(item.id for item in evidence if item.type.value != "code"
          and (selected_paper_ids is None or item.type.value != "paper" or item.id in selected_paper_ids)),
    }
    aliases = _evidence_aliases(evidence, selected_evidence_ids)
    alias_by_id = {real: alias for alias, real in aliases.items()}
    modules = []
    for module in index.modules:
        modules.append({
            "path": module.path,
            "module": module.module,
            "is_entrypoint": module.is_entrypoint,
            "symbols": [{
                "qualified_name": symbol.qualified_name,
                "kind": symbol.kind,
                "semantic_tags": symbol.semantic_tags,
                "bases": symbol.bases[:6],
                "parameters": symbol.parameters[:12],
                "docstring": (symbol.docstring or "")[:160],
                "evidence_id": alias_by_id.get(
                    symbol_evidence.get((module.path, symbol.qualified_name), "")
                ),
            } for symbol in module.symbols
                if (module.path, symbol.qualified_name) in selected_symbol_keys],
            "calls": [{
                "caller": call.caller,
                "callee": call.callee,
                "assigned_to": call.assigned_to,
                "line": call.line,
                "evidence_id": alias_by_id.get(
                    call_evidence.get((module.path, call.line, call.callee), "")
                ),
            } for call in module.calls
                if (module.path, call.line, call.callee) in selected_call_keys],
        })
    context = {
        "outcome": "Plan a traceable first scientific method figure from paper and code.",
        "paper": None if paper is None else {
            "title": paper.title,
            "sections": [{
                "title": section.title,
                "pages": [section.page_start, section.page_end],
            } for section in paper.sections],
        },
        "paper_map": paper_map.model_dump(mode="json") if paper_map else None,
        "repository_map": _compact_repository_map(repository_map, code_context),
        "code_context_selection": code_context.model_dump(mode="json") if code_context else None,
        "repository": {"root": index.root, "modules": modules},
        "evidence_catalog": [
            {**item.model_dump(mode="json"), "id": alias_by_id[item.id]} for item in evidence
            if item.id in selected_evidence_ids and item.type.value != "code"
        ],
        "context_policy": {
            "rule_draft_used": False,
            "code_symbols_included": len(selected_symbol_keys),
            "code_symbols_total": len(symbol_evidence),
            "calls_included": len(selected_call_keys),
            "calls_total": sum(len(module.calls) for module in index.modules),
            "note": "Code evidence IDs are attached directly to structurally ranked repository symbols and calls. Module paths remain complete.",
        },
        "allowed": {
            "figure_types": ["method_pipeline", "model_architecture", "system_pipeline"],
            "templates": [
                "pipeline-horizontal", "pipeline-vertical", "compact-architecture",
                "grouped-swimlanes", "hierarchical-architecture",
            ],
            "themes": ["journal", "colorblind", "monochrome"],
            "sketch_sizes": ["1024x1024", "1536x1024", "1024x1536"],
            "method_stages": {
                "dynamic": True,
                "max_stages": 12,
                "require_ordered_definitions": True,
                "examples": [
                    "input", "preprocessing", "model", "training_objective", "inference", "output",
                ],
            },
        },
        "preferences": {
            "figure_type": preferred_figure_type,
            "template_id": preferred_template_id,
            "theme_id": preferred_theme_id,
        },
        "sketch_attached": sketch_path is not None,
        "visual_inputs": {
            "user_sketch": (
                "hard constraint: preserve its panel count, hierarchy, ordering, density, "
                "component-slot pattern, and overall geometry"
                if sketch_path else None
            ),
            "reference_figures": (
                "soft constraints for information density, text/icon arrangement, grouping, "
                "panel proportions, visual hierarchy, and routing; never copy scientific facts"
                if reference_paths else None
            ),
        },
        "structure_policy": {
            "author_declared_structures_are_primary": True,
            "preserve_declared_scope_and_step_count": True,
            "collapse_code_functions_into_declared_steps": True,
            "do_not_expand_each_implementation_detail_into_a_peer_node": True,
            "declared_structures": (
                [item.model_dump(mode="json") for item in paper_map.declared_structures]
                if paper_map else []
            ),
            "complexity_budget": (
                "For each declared structure shown as a top-level pipeline, use its declared_count "
                "as the primary peer-node budget. Put implementation details inside those nodes "
                "or omit them from the overview instead of creating more peer boxes."
            ),
        },
        "success_criteria": [
            "Semantically align paper claims to code implementation evidence.",
            "Discover domain-specific stages and represent non-serial stage relations such as parallelism, conditions, and feedback.",
            "Make the main method path immediately scannable.",
            "Use groups and visual importance to express hierarchy.",
            "Report evidence-backed paper/code inconsistencies.",
        ],
    }
    return PlanningPrompt(
        system=SYSTEM_INSTRUCTION,
        user=json.dumps(context, ensure_ascii=False, separators=(",", ":")),
        response_schema=JointFigurePlan.model_json_schema(),
        sketch_path=str(Path(sketch_path).resolve()) if sketch_path else None,
        image_paths=[
            *([str(Path(sketch_path).resolve())] if sketch_path else []),
            *(str(Path(path).resolve()) for path in (reference_paths or [])[:4]),
        ],
        image_roles=[
            *(["user_sketch_hard"] if sketch_path else []),
            *("reference_figure_soft" for _ in (reference_paths or [])[:4]),
        ],
        evidence_aliases=aliases,
    )


def _compact_repository_map(
    repository_map: RepositoryMap | None,
    code_context: CodeContextSelection | None,
) -> dict | None:
    if repository_map is None:
        return None
    payload = repository_map.model_dump(mode="json")
    if code_context is None:
        return payload
    selected = set(code_context.selected_evidence_ids)
    components = [
        item for item in payload["components"] if item["evidence_id"] in selected
    ]
    kept_ids = {item["id"] for item in components}
    payload["components"] = components
    payload["subsystems"] = {
        name: [component_id for component_id in component_ids if component_id in kept_ids]
        for name, component_ids in payload["subsystems"].items()
        if any(component_id in kept_ids for component_id in component_ids)
    }
    payload["prompt_components"] = len(components)
    return payload


def _evidence_aliases(evidence: list[EvidenceRef], selected: set[str]) -> dict[str, str]:
    counters = {"paper": 0, "code": 0, "user": 0}
    prefixes = {"paper": "P", "code": "C", "user": "U"}
    aliases: dict[str, str] = {}
    for item in evidence:
        if item.id not in selected:
            continue
        kind = item.type.value
        counters[kind] += 1
        aliases[f"{prefixes[kind]}{counters[kind]:03d}"] = item.id
    return aliases


def _select_calls(index: RepositoryIndex, call_evidence: dict[tuple[str, int, str], str],
                  limit: int = 100) -> set[tuple[str, int, str]]:
    project_names = {
        symbol.qualified_name.rsplit(".", 1)[-1].lower()
        for module in index.modules for symbol in module.symbols
    }
    important_callers = {
        symbol.qualified_name
        for module in index.modules for symbol in module.symbols
        if symbol.semantic_tags or symbol.kind == "class"
    }
    domain_terms = (
        "forward", "encode", "decode", "model", "layer", "attention", "loss",
        "optim", "train", "infer", "predict", "evaluate", "dataset", "loader",
        "transform", "feature", "token", "beam", "search", "metric",
    )
    ranked: list[tuple[int, str, int, str]] = []
    for module in index.modules:
        for call in module.calls:
            key = (module.path, call.line, call.callee)
            if key not in call_evidence:
                continue
            callee = call.callee.lower()
            leaf = callee.rsplit(".", 1)[-1]
            score = 0
            if module.is_entrypoint:
                score += 6
            if any(call.caller.startswith(owner) for owner in important_callers):
                score += 5
            if leaf in project_names:
                score += 5
            if any(term in callee for term in domain_terms):
                score += 3
            if call.assigned_to:
                score += 1
            ranked.append((score, module.path, call.line, call.callee))
    ranked.sort(key=lambda item: (-item[0], item[1], item[2], item[3]))
    return {(path, line, callee) for _, path, line, callee in ranked[:limit]}


def _select_symbols(index: RepositoryIndex, selected_calls: set[tuple[str, int, str]],
                    limit: int = 140) -> set[tuple[str, str]]:
    referenced = {callee.lower().rsplit(".", 1)[-1] for _, _, callee in selected_calls}
    callers = {
        call.caller for module in index.modules for call in module.calls
        if (module.path, call.line, call.callee) in selected_calls
    }
    domain_terms = (
        "model", "encoder", "decoder", "network", "layer", "attention", "forward",
        "train", "loss", "objective", "infer", "predict", "decode", "search",
        "dataset", "loader", "preprocess", "feature", "token", "output", "metric",
    )
    ranked: list[tuple[int, str, str]] = []
    for module in index.modules:
        module_domain = any(term in module.path.lower() for term in domain_terms)
        for symbol in module.symbols:
            name = symbol.qualified_name.rsplit(".", 1)[-1].lower()
            score = 0
            if module.is_entrypoint:
                score += 8
            if symbol.semantic_tags:
                score += 9
            if symbol.kind == "class":
                score += 5
            if name in referenced:
                score += 7
            if any(caller.startswith(symbol.qualified_name) or symbol.qualified_name.startswith(caller)
                   for caller in callers):
                score += 7
            if any(term in name for term in domain_terms):
                score += 4
            if module_domain:
                score += 2
            if symbol.docstring:
                score += 1
            ranked.append((score, module.path, symbol.qualified_name))
    ranked.sort(key=lambda item: (-item[0], item[1], item[2]))
    return {(path, qualified) for _, path, qualified in ranked[:limit]}
