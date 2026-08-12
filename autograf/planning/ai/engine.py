"""Validation and conversion of an AI joint plan into Figure IR."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from autograf.paper import PaperDocument
from autograf.planning.ai.context import (
    CodeContextSelection, PaperMap, RepositoryMap, build_code_selection_prompt,
    build_paper_map, build_paper_map_prompt, build_repository_map, select_code_context,
)
from autograf.planning.ai.models import JointFigurePlan, PlannedStage
from autograf.planning.ai.prompt import build_planning_prompt
from autograf.planning.ai.provider import PlanningProvider
from autograf.repository import RepositoryIndex
from autograf.schema import Canvas, Edge, EvidenceRef, EvidenceType, FigureDocument, Group, Node
from autograf.schema import FigureType


def plan_joint_figure(
    index: RepositoryIndex,
    evidence: list[EvidenceRef],
    baseline: FigureDocument,
    paper: PaperDocument | None,
    provider: PlanningProvider,
    *,
    preferred_figure_type: str | None = None,
    preferred_template_id: str | None = None,
    preferred_theme_id: str | None = None,
    sketch_path: str | Path | None = None,
    reference_paths: list[str | Path] | None = None,
    progress: Callable[[str], None] | None = None,
) -> tuple[FigureDocument, JointFigurePlan]:
    if progress:
        progress("mapping_repository")
    repository_map = build_repository_map(index, evidence)
    paper_map: PaperMap | None = None
    code_context: CodeContextSelection | None = None
    context_warnings: list[str] = []
    structured = getattr(provider, "create_structured", None)
    if paper is not None:
        if progress:
            progress("mapping_paper")
        paper_map = build_paper_map(paper, evidence)
        if callable(structured):
            local_paper_map = paper_map
            try:
                candidate = PaperMap.model_validate(
                    structured(build_paper_map_prompt(paper, evidence), PaperMap)
                )
                paper_map = _sanitize_paper_map(candidate, evidence, local_paper_map)
            except Exception as exc:
                paper_map = local_paper_map
                context_warnings.append(f"AI Paper Map fallback: {type(exc).__name__}: {exc}"[:500])
        paper_map = _resolve_paper_map_stages(paper_map)
        _validate_paper_map(paper_map, evidence)
        if progress:
            progress("selecting_code_context")
        code_context = select_code_context(paper_map, repository_map)
        if callable(structured):
            local_code_context = code_context
            try:
                candidate = CodeContextSelection.model_validate(
                    structured(build_code_selection_prompt(paper_map, repository_map), CodeContextSelection)
                )
                code_context = _sanitize_code_context(
                    candidate, evidence, paper_map, repository_map,
                )
            except Exception as exc:
                code_context = local_code_context
                context_warnings.append(f"AI code-context fallback: {type(exc).__name__}: {exc}"[:500])
        _validate_code_context(code_context, evidence)
    if progress:
        progress("planning_figure_ir")
    prompt = build_planning_prompt(
        index, evidence, baseline, paper,
        preferred_figure_type=preferred_figure_type,
        preferred_template_id=preferred_template_id,
        preferred_theme_id=preferred_theme_id,
        sketch_path=sketch_path,
        reference_paths=reference_paths,
        paper_map=paper_map,
        repository_map=repository_map,
        code_context=code_context,
    )
    plan = provider.create_plan(prompt)
    plan, evidence_repairs = _resolve_evidence_ids(plan, prompt.evidence_aliases, evidence)
    plan, stage_repairs = _resolve_plan_stages(plan)
    _validate_plan(plan, evidence, sketch_path is not None)
    if preferred_figure_type is not None and plan.figure_type.value != preferred_figure_type:
        plan = plan.model_copy(update={"figure_type": FigureType(preferred_figure_type)})
    used_ids = {evidence_id for node in plan.nodes for evidence_id in node.evidence_ids}
    used_ids.update(evidence_id for edge in plan.edges for evidence_id in edge.evidence_ids)
    for alignment in plan.alignments:
        used_ids.update(alignment.paper_evidence_ids)
        used_ids.update(alignment.code_evidence_ids)
    for relation in plan.stage_relations:
        used_ids.update(relation.evidence_ids)
    for issue in plan.inconsistencies:
        used_ids.update(issue.paper_evidence_ids)
        used_ids.update(issue.code_evidence_ids)
    figure_id = re.sub(r"[^a-z0-9]+", "-", Path(index.root).name.lower()).strip("-")
    document = FigureDocument(
        id=f"{figure_id or 'repository'}-joint-method",
        title=plan.title,
        figure_type=plan.figure_type,
        canvas=Canvas(
            width=plan.visual_specification.canvas_width,
            height=plan.visual_specification.canvas_height,
            reading_direction=plan.visual_specification.reading_direction,
        ),
        groups=[Group(**group.model_dump()) for group in plan.groups],
        nodes=[Node(
            id=node.id, label=node.label, role=node.role, description=node.description,
            group_id=node.group_id, evidence_ids=node.evidence_ids,
            metadata={
                "method_stage": node.stage,
                "visual_importance": node.visual_importance,
                "planner": "ai_joint",
            },
        ) for node in plan.nodes],
        edges=[Edge(**edge.model_dump(exclude_none=True)) for edge in plan.edges],
        evidence=[item for item in evidence if item.id in used_ids],
        metadata={
            "generator": "autograf.ai-joint.v2",
            "repository_root": index.root,
            "paper_title": paper.title if paper else None,
            "planning_rationale": plan.rationale,
            "method_stages": [item.model_dump(mode="json") for item in plan.stages],
            "stage_relations": [item.model_dump(mode="json") for item in plan.stage_relations],
            "method_structure": _method_structure(plan),
            "semantic_alignments": [item.model_dump(mode="json") for item in plan.alignments],
            "inconsistencies": [item.model_dump(mode="json") for item in plan.inconsistencies],
            "sketch_guidance_applied": plan.sketch_guidance_applied,
            "evidence_id_repairs": evidence_repairs,
            "stage_id_repairs": stage_repairs,
            "ai_selected_template_id": plan.template_id,
            "ai_selected_theme_id": plan.theme_id,
            "visual_specification": plan.visual_specification.model_dump(mode="json"),
            "paper_map": paper_map.model_dump(mode="json") if paper_map else None,
            "repository_map": repository_map.model_dump(mode="json"),
            "code_context_selection": code_context.model_dump(mode="json") if code_context else None,
            "context_warnings": context_warnings,
        },
    )
    return document, plan


def _validate_paper_map(paper_map: PaperMap, evidence: list[EvidenceRef]) -> None:
    paper_ids = {item.id for item in evidence if item.type == EvidenceType.PAPER}
    unknown = sorted({item.evidence_id for item in paper_map.items} - paper_ids)
    if unknown:
        raise ValueError(f"Paper Map references unknown paper evidence: {', '.join(unknown)}")
    stage_ids = {stage.id for stage in paper_map.stages}
    unknown_stages = sorted({item.stage for item in paper_map.items} - stage_ids) if stage_ids else set()
    if unknown_stages:
        raise ValueError(f"Paper Map references unknown stages: {', '.join(unknown_stages)}")
    declared_ids = {
        evidence_id
        for structure in paper_map.declared_structures
        for evidence_id in [*structure.evidence_ids,
                            *(item for step in structure.steps for item in step.evidence_ids)]
    }
    unknown_declared = sorted(declared_ids - paper_ids)
    if unknown_declared:
        raise ValueError(
            f"Paper Map declared structures reference unknown paper evidence: "
            f"{', '.join(unknown_declared)}"
        )


def _resolve_paper_map_stages(paper_map: PaperMap) -> PaperMap:
    result = paper_map.model_copy(deep=True)
    for item in result.items:
        item.stage = _resolve_stage_name(item.stage, result.stages)
    stage_ids = {stage.id for stage in result.stages}
    unknown = list(dict.fromkeys(item.stage for item in result.items if item.stage not in stage_ids))
    for value in unknown:
        if len(result.stages) >= 12:
            raise ValueError(
                f"Paper Map has no capacity to recover unknown stage {value!r}; "
                "the provider must return at most 12 consistent stages"
            )
        base_id = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "stage"
        stage_id = base_id
        suffix = 2
        while stage_id in stage_ids:
            stage_id = f"{base_id}-{suffix}"
            suffix += 1
        result.stages.append(PlannedStage(
            id=stage_id, label=value,
            description="Recovered from an evidence item's AI-assigned stage label.",
            order=len(result.stages),
        ))
        stage_ids.add(stage_id)
        for item in result.items:
            if item.stage == value:
                item.stage = stage_id
    return result


def _resolve_plan_stages(plan: JointFigurePlan) -> tuple[JointFigurePlan, list[dict[str, str]]]:
    result = plan.model_copy(deep=True)
    repairs: list[dict[str, str]] = []

    def resolve(value: str) -> str:
        resolved = _resolve_stage_name(value, result.stages)
        if resolved != value:
            repairs.append({"provided": value, "resolved": resolved})
        return resolved

    for node in result.nodes:
        node.stage = resolve(node.stage)
    for relation in result.stage_relations:
        relation.source = resolve(relation.source)
        relation.target = resolve(relation.target)
    known = {stage.id for stage in result.stages}
    missing = list(dict.fromkeys([
        *(node.stage for node in result.nodes if node.stage not in known),
        *(relation.source for relation in result.stage_relations if relation.source not in known),
        *(relation.target for relation in result.stage_relations if relation.target not in known),
    ]))
    for value in missing:
        if len(result.stages) >= 12:
            break
        stage_id = _unique_stage_id(value, {stage.id for stage in result.stages})
        result.stages.append(PlannedStage(
            id=stage_id, label=value,
            description="Recovered from an AI-assigned figure stage label.",
            order=len(result.stages),
        ))
        for node in result.nodes:
            if node.stage == value:
                node.stage = stage_id
                repairs.append({"provided": value, "resolved": stage_id, "reason": "stage_recovered"})
        for relation in result.stage_relations:
            if relation.source == value:
                relation.source = stage_id
                repairs.append({"provided": value, "resolved": stage_id, "reason": "stage_recovered"})
            if relation.target == value:
                relation.target = stage_id
                repairs.append({"provided": value, "resolved": stage_id, "reason": "stage_recovered"})
    return result, repairs


def _resolve_stage_name(value: str, stages) -> str:
    if not stages:
        return value
    direct = {stage.id: stage.id for stage in stages}
    direct.update({stage.id.lower(): stage.id for stage in stages})
    direct.update({stage.label.lower(): stage.id for stage in stages})
    if value in direct:
        return direct[value]
    lowered = value.lower()
    if lowered in direct:
        return direct[lowered]
    key = _stage_key(value)
    candidates = {
        stage.id for stage in stages
        if key in {_stage_key(stage.id), _stage_key(stage.label)}
    }
    if len(candidates) == 1:
        return next(iter(candidates))
    value_tokens = _stage_tokens(value)
    scored = []
    for stage in stages:
        tokens = _stage_tokens(f"{stage.id} {stage.label}")
        overlap = len(value_tokens & tokens)
        if overlap:
            scored.append((overlap / len(value_tokens | tokens), overlap, stage.id))
    if scored:
        scored.sort(reverse=True)
        if len(scored) == 1 or scored[0][:2] > scored[1][:2]:
            return scored[0][2]
    return value


def _stage_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def _stage_tokens(value: str) -> set[str]:
    synonyms = {
        "design": "architecture", "architectural": "architecture",
        "system": "system", "systems": "system", "modeling": "model",
        "modelling": "model", "prediction": "inference", "generation": "inference",
        "results": "output", "result": "output", "outputs": "output",
    }
    tokens = re.findall(r"[a-z0-9]+", value.lower())
    return {synonyms.get(token, token) for token in tokens if token not in {"and", "the", "stage", "phase"}}


def _unique_stage_id(value: str, known: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "stage"
    candidate, suffix = base, 2
    while candidate in known:
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


def _validate_code_context(selection: CodeContextSelection, evidence: list[EvidenceRef]) -> None:
    code_ids = {item.id for item in evidence if item.type == EvidenceType.CODE}
    paper_ids = {item.id for item in evidence if item.type == EvidenceType.PAPER}
    unknown_code = sorted(set(selection.selected_evidence_ids) - code_ids)
    unknown_paper = sorted(set(selection.unmatched_paper_evidence_ids) - paper_ids)
    if unknown_code:
        raise ValueError(f"code context references unknown code evidence: {', '.join(unknown_code)}")
    if unknown_paper:
        raise ValueError(f"code context references unknown paper evidence: {', '.join(unknown_paper)}")


def _sanitize_code_context(
    selection: CodeContextSelection, evidence: list[EvidenceRef],
    paper_map: PaperMap, repository_map: RepositoryMap,
) -> CodeContextSelection:
    code_ids = {item.id for item in evidence if item.type == EvidenceType.CODE}
    selected: list[str] = []
    removed: list[str] = []
    for evidence_id in selection.selected_evidence_ids:
        if evidence_id in selected:
            continue
        if evidence_id not in code_ids:
            removed.append(evidence_id)
            continue
        selected.append(evidence_id)
    if not selected:
        fallback = select_code_context(paper_map, repository_map)
        selected = fallback.selected_evidence_ids
    rationale = selection.rationale
    if removed:
        rationale = f"{rationale} Removed unknown advisory evidence IDs: {', '.join(removed)}."[:1200]
    paper_ids = {item.id for item in evidence if item.type == EvidenceType.PAPER}
    unmatched = list(dict.fromkeys(
        item for item in selection.unmatched_paper_evidence_ids if item in paper_ids
    ))
    return selection.model_copy(update={
        "selected_evidence_ids": selected, "unmatched_paper_evidence_ids": unmatched,
        "rationale": rationale,
    })


def _sanitize_paper_map(
    paper_map: PaperMap, evidence: list[EvidenceRef], fallback: PaperMap,
) -> PaperMap:
    paper_ids = {item.id for item in evidence if item.type == EvidenceType.PAPER}
    items = []
    seen = set()
    for item in paper_map.items:
        if item.evidence_id in paper_ids and item.evidence_id not in seen:
            items.append(item)
            seen.add(item.evidence_id)
    if not items:
        return fallback
    structures = []
    for structure in paper_map.declared_structures:
        referenced = {
            *structure.evidence_ids,
            *(item for step in structure.steps for item in step.evidence_ids),
        }
        if referenced and referenced <= paper_ids:
            structures.append(structure)
    return paper_map.model_copy(update={"items": items, "declared_structures": structures})


def _method_structure(plan: JointFigurePlan) -> dict[str, list[str]]:
    return {
        stage.id: [node.id for node in plan.nodes if node.stage == stage.id]
        for stage in sorted(plan.stages, key=lambda item: item.order)
    } if plan.stages else {
        stage: [node.id for node in plan.nodes if node.stage == stage]
        for stage in dict.fromkeys(node.stage for node in plan.nodes)
    }


def _resolve_evidence_ids(
    plan: JointFigurePlan, aliases: dict[str, str], evidence: list[EvidenceRef],
) -> tuple[JointFigurePlan, list[dict[str, str]]]:
    result = plan.model_copy(deep=True)
    known = {item.id for item in evidence}
    repairs: list[dict[str, str]] = []

    def resolve(value: str) -> str:
        if value in known:
            return value
        # Models occasionally echo an alias with casing changes or append a
        # token suffix (for example ``C118eb5dc3d86`` for ``C118``). Resolve
        # only when the stable prefix and numeric slot identify one alias.
        folded_known = {item.casefold(): item for item in known}
        if value.casefold() in folded_known:
            resolved = folded_known[value.casefold()]
            repairs.append({"provided": value, "resolved": resolved, "reason": "case_normalized"})
            return resolved
        # Some models compress canonical IDs such as ``code-8142e3284f34`` to
        # ``C8142e3284f34``. Match the complete suffix before interpreting the
        # value as a three-digit prompt alias.
        compact_match = re.fullmatch(r"([PCU])([A-Fa-f0-9]{8,})", value)
        if compact_match:
            prefixes = {"P": "paper-", "C": "code-", "U": "user-"}
            canonical = f"{prefixes[compact_match.group(1).upper()]}{compact_match.group(2).lower()}"
            canonical_candidates = [item for item in known if item.casefold() == canonical.casefold()]
            if len(canonical_candidates) == 1:
                resolved = canonical_candidates[0]
                repairs.append({"provided": value, "resolved": resolved,
                                "reason": "compact_canonical_id"})
                return resolved
        alias_match = re.fullmatch(r"([PCU])(\d{3})(?:[A-Za-z0-9_-]+)?", value, re.IGNORECASE)
        if alias_match:
            alias = f"{alias_match.group(1).upper()}{alias_match.group(2)}"
            alias_candidates = [key for key in aliases if key.casefold() == alias.casefold()]
            if len(alias_candidates) == 1:
                resolved = aliases[alias_candidates[0]]
                repairs.append({"provided": value, "alias": alias_candidates[0],
                                "resolved": resolved, "reason": "alias_suffix_normalized"})
                return resolved
        if value in aliases:
            return aliases[value]
        candidates = [alias for alias in aliases if _hamming_distance(value, alias) == 1]
        if len(candidates) == 1:
            resolved = aliases[candidates[0]]
            repairs.append({"provided": value, "alias": candidates[0], "resolved": resolved})
            return resolved
        return value

    for node in result.nodes:
        node.evidence_ids = [resolve(item) for item in node.evidence_ids]
    for edge in result.edges:
        edge.evidence_ids = [resolve(item) for item in edge.evidence_ids]
    for relation in result.stage_relations:
        relation.evidence_ids = [resolve(item) for item in relation.evidence_ids]
    for alignment in result.alignments:
        alignment.paper_evidence_ids = [resolve(item) for item in alignment.paper_evidence_ids]
        alignment.code_evidence_ids = [resolve(item) for item in alignment.code_evidence_ids]
    for issue in result.inconsistencies:
        issue.paper_evidence_ids = [resolve(item) for item in issue.paper_evidence_ids]
        issue.code_evidence_ids = [resolve(item) for item in issue.code_evidence_ids]
    return result, repairs


def _hamming_distance(left: str, right: str) -> int:
    if len(left) != len(right):
        return max(len(left), len(right))
    return sum(a != b for a, b in zip(left, right))


def _validate_plan(plan: JointFigurePlan, evidence: list[EvidenceRef], sketch_attached: bool) -> None:
    known = {item.id: item for item in evidence}
    stage_ids = {stage.id for stage in plan.stages}
    if stage_ids:
        unknown_stages = sorted({node.stage for node in plan.nodes} - stage_ids)
        if unknown_stages:
            raise ValueError(f"plan references unknown stages: {', '.join(unknown_stages)}")
        for relation in plan.stage_relations:
            if relation.source not in stage_ids or relation.target not in stage_ids:
                raise ValueError("stage relation references an unknown stage")
    all_refs = {item for node in plan.nodes for item in node.evidence_ids}
    all_refs.update(item for edge in plan.edges for item in edge.evidence_ids)
    for alignment in plan.alignments:
        all_refs.update(alignment.paper_evidence_ids)
        all_refs.update(alignment.code_evidence_ids)
        if any(item in known and known[item].type != EvidenceType.PAPER
               for item in alignment.paper_evidence_ids):
            raise ValueError("semantic alignment uses non-paper evidence as a paper claim")
        if any(item in known and known[item].type != EvidenceType.CODE
               for item in alignment.code_evidence_ids):
            raise ValueError("semantic alignment uses non-code evidence as implementation")
    for relation in plan.stage_relations:
        all_refs.update(relation.evidence_ids)
    for issue in plan.inconsistencies:
        all_refs.update(issue.paper_evidence_ids)
        all_refs.update(issue.code_evidence_ids)
        if any(item in known and known[item].type != EvidenceType.PAPER
               for item in issue.paper_evidence_ids):
            raise ValueError("inconsistency uses non-paper evidence as a paper claim")
        if any(item in known and known[item].type != EvidenceType.CODE
               for item in issue.code_evidence_ids):
            raise ValueError("inconsistency uses non-code evidence as implementation")
    unknown = sorted(all_refs - set(known))
    if unknown:
        raise ValueError(f"AI plan references unknown evidence: {', '.join(unknown)}")
    if plan.sketch_guidance_applied and not sketch_attached:
        raise ValueError("AI plan claims sketch guidance without an attached sketch")
