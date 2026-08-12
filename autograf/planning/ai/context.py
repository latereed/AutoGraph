"""Stage contracts and deterministic fallbacks for joint method planning."""

from __future__ import annotations

import json
from collections import Counter, defaultdict

from pydantic import BaseModel, ConfigDict, Field, model_validator

from autograf.paper import PaperDocument
from autograf.planning.ai.models import MethodStage, PlannedStage
from autograf.repository import RepositoryIndex
from autograf.schema import EvidenceRef, EvidenceType


class ContextModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StructuredPlanningPrompt(ContextModel):
    stage: str
    system: str
    user: str
    response_schema: dict


class PaperMapItem(ContextModel):
    evidence_id: str
    stage: str = Field(min_length=1, max_length=80)
    summary: str = Field(min_length=1, max_length=280)
    importance: int = Field(ge=1, le=5)


class DeclaredStep(ContextModel):
    order: int = Field(ge=1, le=30)
    label: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=300)
    evidence_ids: list[str] = Field(min_length=1, max_length=10)


class DeclaredStructure(ContextModel):
    scope: str = Field(min_length=1, max_length=120)
    declared_count: int = Field(ge=2, le=30)
    steps: list[DeclaredStep] = Field(min_length=2, max_length=30)
    evidence_ids: list[str] = Field(min_length=1, max_length=20)
    confidence: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def declared_count_matches_steps(self):
        if self.declared_count != len(self.steps):
            raise ValueError("declared_count must match the number of declared steps")
        return self


class PaperMap(ContextModel):
    title: str
    method_summary: str = Field(min_length=1, max_length=1200)
    stages: list[PlannedStage] = Field(default_factory=list, max_length=12)
    items: list[PaperMapItem] = Field(min_length=1, max_length=40)
    declared_structures: list[DeclaredStructure] = Field(default_factory=list, max_length=12)


class RepositoryMapComponent(ContextModel):
    id: str
    label: str
    module_path: str
    kind: str
    semantic_tags: list[str] = Field(default_factory=list)
    evidence_id: str
    importance: int = Field(ge=1, le=5)
    calls: list[str] = Field(default_factory=list, max_length=30)


class RepositoryMap(ContextModel):
    root: str
    entrypoints: list[str] = Field(default_factory=list)
    subsystems: dict[str, list[str]] = Field(default_factory=dict)
    components: list[RepositoryMapComponent] = Field(default_factory=list, max_length=240)
    configuration_files: list[str] = Field(default_factory=list)
    total_components: int = Field(default=0, ge=0)
    omitted_components: int = Field(default=0, ge=0)


MAX_REPOSITORY_MAP_COMPONENTS = 240


class CodeContextSelection(ContextModel):
    selected_evidence_ids: list[str] = Field(min_length=1, max_length=160)
    rationale: str = Field(min_length=1, max_length=1200)
    unmatched_paper_evidence_ids: list[str] = Field(default_factory=list, max_length=40)


_STAGE_TERMS: tuple[tuple[MethodStage, tuple[str, ...]], ...] = (
    (MethodStage.TRAINING_OBJECTIVE, ("loss", "objective", "optimizer", "train", "training", "regulariz")),
    (MethodStage.INFERENCE, ("inference", "infer", "decode", "predict", "generation", "beam search")),
    (MethodStage.PREPROCESSING, ("preprocess", "normaliz", "augment", "tokeniz", "feature extraction", "transform")),
    (MethodStage.MODEL, ("encoder", "decoder", "network", "model", "attention", "layer", "representation")),
    (MethodStage.OUTPUT, ("output", "result", "prediction", "classification", "transcription", "segmentation")),
    (MethodStage.INPUT, ("input", "dataset", "sample", "image", "audio", "text", "data")),
)


def build_paper_map(paper: PaperDocument, evidence: list[EvidenceRef]) -> PaperMap:
    evidence_by_quote = {
        item.quote: item.id for item in evidence if item.type == EvidenceType.PAPER and item.quote
    }
    items: list[PaperMapItem] = []
    for claim in paper.method_claims:
        evidence_id = evidence_by_quote.get(claim.text)
        if not evidence_id:
            continue
        stage = _stage_for_text(claim.text)
        importance = 5 if claim.section.lower() in {"method", "methods", "methodology", "approach"} else 3
        items.append(PaperMapItem(
            evidence_id=evidence_id, stage=stage, summary=claim.text[:280], importance=importance,
        ))
    if not items:
        raise ValueError("paper contains no method evidence for Paper Map")
    summary = " ".join(item.summary for item in items[:5])[:1200]
    stages = [PlannedStage(
        id=str(stage), label=str(stage).replace("_", " ").title(),
        description="Fallback stage inferred without an AI provider.", order=index,
    ) for index, stage in enumerate(dict.fromkeys(item.stage for item in items))]
    return PaperMap(title=paper.title, method_summary=summary, stages=stages, items=items[:40])


def build_repository_map(index: RepositoryIndex, evidence: list[EvidenceRef]) -> RepositoryMap:
    evidence_by_symbol = {
        (item.path, item.symbol): item.id
        for item in evidence if item.type == EvidenceType.CODE and item.path and item.symbol
        and item.quote and not item.quote.startswith("calls ")
    }
    calls_by_owner: dict[str, list[str]] = defaultdict(list)
    call_count: Counter[str] = Counter()
    for module in index.modules:
        for call in module.calls:
            calls_by_owner[call.caller].append(call.callee)
            call_count[call.caller] += 1
            call_count[call.callee] += 1
    components: list[RepositoryMapComponent] = []
    for module in index.modules:
        for symbol in module.symbols:
            evidence_id = evidence_by_symbol.get((module.path, symbol.qualified_name))
            if not evidence_id:
                continue
            score = 1 + min(2, call_count[symbol.qualified_name])
            if module.is_entrypoint:
                score += 2
            if symbol.semantic_tags:
                score += 1
            components.append(RepositoryMapComponent(
                id=symbol.qualified_name, label=symbol.qualified_name.rsplit(".", 1)[-1],
                module_path=module.path, kind=symbol.kind, semantic_tags=symbol.semantic_tags,
                evidence_id=evidence_id, importance=min(5, score),
                calls=calls_by_owner[symbol.qualified_name][:30],
            ))
    components.sort(key=lambda item: (
        -item.importance, -call_count[item.id], item.module_path, item.id,
    ))
    total_components = len(components)
    components = components[:MAX_REPOSITORY_MAP_COMPONENTS]
    subsystems: dict[str, list[str]] = defaultdict(list)
    for component in components:
        subsystem = component.module_path.split("/", 1)[0] if "/" in component.module_path else component.module_path
        subsystems[subsystem].append(component.id)
    return RepositoryMap(
        root=index.root,
        entrypoints=[module.path for module in index.modules if module.is_entrypoint],
        subsystems=dict(subsystems), components=components,
        configuration_files=[config.path for config in index.config_files],
        total_components=total_components,
        omitted_components=max(0, total_components - len(components)),
    )


def select_code_context(paper_map: PaperMap, repository_map: RepositoryMap, *, limit: int = 100) -> CodeContextSelection:
    # This is only a deterministic fallback for tests or explicit non-AI planning.
    selected = [component.evidence_id for component in repository_map.components[:limit]]
    return CodeContextSelection(
        selected_evidence_ids=selected,
        rationale="Selected structurally important entry points, tagged symbols, and frequently connected components.",
        unmatched_paper_evidence_ids=[],
    )


def build_paper_map_prompt(paper: PaperDocument, evidence: list[EvidenceRef]) -> StructuredPlanningPrompt:
    candidates = [item.model_dump(mode="json") for item in evidence if item.type == EvidenceType.PAPER]
    system = (
        "You extract a compact, evidence-grounded scientific method map from a paper. "
        "Select only supplied paper evidence IDs. First summarize the method into a small, "
        "domain-appropriate ordered list of stages; stages may be named freely and must not be "
        "forced into a generic six-stage template. Assign every selected item to one of your stages. "
        "Do not invent claims. In the same pass, identify author-declared structures such as "
        "'consists of N stages', numbered method lists, ordered README pipelines, subsection "
        "sequences, and figure-caption step lists. Record their exact scope: a declared five-step "
        "data-generation subpipeline is not a claim that the entire method has five stages. Bind "
        "every declared structure and step to supplied paper evidence IDs."
    )
    user = json.dumps({"paper_title": paper.title, "evidence": candidates, "max_items": 30}, ensure_ascii=False)
    return StructuredPlanningPrompt(
        stage="paper_map", system=system, user=user, response_schema=PaperMap.model_json_schema(),
    )


def build_code_selection_prompt(paper_map: PaperMap, repository_map: RepositoryMap) -> StructuredPlanningPrompt:
    system = (
        "You select the smallest code context needed to implement or assess a paper method map. "
        "Use only component evidence IDs supplied in the repository map. Prefer execution paths, "
        "data flow, model modules, and objective/inference code. Explicitly list paper evidence without a counterpart. "
        "Never emit placeholders, examples, deduplication markers, or invented evidence IDs."
    )
    user = json.dumps({
        "paper_map": paper_map.model_dump(mode="json"),
        "repository_map": repository_map.model_dump(mode="json"),
    }, ensure_ascii=False, separators=(",", ":"))
    return StructuredPlanningPrompt(
        stage="code_context_selection", system=system, user=user,
        response_schema=CodeContextSelection.model_json_schema(),
    )


def _stage_for_text(text: str) -> str:
    lowered = text.lower()
    for stage, terms in _STAGE_TERMS:
        if any(term in lowered for term in terms):
            return stage
    return MethodStage.MODEL.value
