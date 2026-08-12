"""Evidence-grounded rules for Python and PyTorch method diagrams."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from autograf.evidence import EvidenceCatalog
from autograf.repository import CallRecord, ModuleRecord, RepositoryIndex, SymbolRecord
from autograf.schema import Canvas, Edge, EvidenceRef, FigureDocument, FigureType, Node, NodeRole


@dataclass
class _Candidate:
    key: str
    label: str
    role: NodeRole
    order: int
    evidence_ids: list[str] = field(default_factory=list)
    code_symbols: list[str] = field(default_factory=list)


def plan_repository_figure(index: RepositoryIndex, catalog: EvidenceCatalog) -> FigureDocument:
    candidates: dict[str, _Candidate] = {}
    for module in index.modules:
        for symbol in module.symbols:
            _add_symbol_candidates(candidates, module, symbol, catalog)
        for call in module.calls:
            _add_call_candidates(candidates, module, call, catalog)

    if not candidates:
        _add_fallback_candidate(candidates, index, catalog)
    ordered = sorted(candidates.values(), key=lambda item: (item.order, item.label.lower(), item.key))
    nodes = _build_nodes(ordered)
    edges = [Edge(
        id=f"flow-{index}", source=nodes[index].id, target=nodes[index + 1].id,
        label=_edge_label(nodes[index].role, nodes[index + 1].role),
    ) for index in range(len(nodes) - 1)]
    used_evidence = {item for node in nodes for item in node.evidence_ids}
    evidence = [record for record in catalog.records if record.id in used_evidence]
    width = max(1200, 160 + len(nodes) * 300)
    name = Path(index.root).name
    return FigureDocument(
        id=f"{_node_id(name)}-method", title=f"{name} repository method overview",
        figure_type=FigureType.METHOD_PIPELINE,
        canvas=Canvas(width=width, height=700), nodes=nodes, edges=edges,
        evidence=evidence,
        metadata={
            "generator": "autograf.rules.v1", "repository_root": index.root,
            "config_files": [item.model_dump(mode="json") for item in index.config_files],
        },
    )


def _add_symbol_candidates(candidates: dict[str, _Candidate], module: ModuleRecord,
                           symbol: SymbolRecord, catalog: EvidenceCatalog) -> None:
    evidence_id = catalog.for_symbol(module, symbol)
    name = symbol.qualified_name.rsplit(".", 1)[-1]
    if "dataset" in symbol.semantic_tags:
        _merge(candidates, "dataset", name, NodeRole.INPUT, 10, evidence_id, symbol.qualified_name)
    if "model" in symbol.semantic_tags:
        _merge(candidates, f"model-{name}", _humanize(name), NodeRole.MODEL, 40,
               evidence_id, symbol.qualified_name)
    if "training" in symbol.semantic_tags:
        _merge(candidates, "training", "Training loop", NodeRole.PROCESS, 35,
               evidence_id, symbol.qualified_name)
    if "evaluation" in symbol.semantic_tags:
        _merge(candidates, "evaluation", "Evaluation", NodeRole.OUTPUT, 90,
               evidence_id, symbol.qualified_name)


def _add_call_candidates(candidates: dict[str, _Candidate], module: ModuleRecord,
                         call: CallRecord, catalog: EvidenceCatalog) -> None:
    evidence_id = catalog.for_call(module, call)
    callee = call.callee.lower()
    assigned = (call.assigned_to or "").lower()
    if assigned.endswith("dataset") or callee.endswith(("dataset", "imagefolder")):
        _merge(candidates, "dataset", _humanize(call.callee.rsplit(".", 1)[-1]),
               NodeRole.INPUT, 10, evidence_id, call.caller)
    if "dataloader" in callee:
        _merge(candidates, "data-loader", "Data loading", NodeRole.PROCESS, 20,
               evidence_id, call.caller)
    if any(token in callee for token in ("transform", "preprocess", "tokeniz", "augment")):
        _merge(candidates, "preprocessing", "Preprocessing", NodeRole.PROCESS, 30,
               evidence_id, call.caller)
    if any(token in callee for token in ("loss", "crossentropy", "mse", "nll")) or assigned in {"loss", "criterion", "loss_fn"}:
        _merge(candidates, "loss", "Loss function", NodeRole.PROCESS, 50,
               evidence_id, call.caller)
    if any(token in callee for token in ("optim.", "optimizer", ".adam", ".sgd", ".adamw")) or assigned == "optimizer":
        _merge(candidates, "optimizer", "Optimization", NodeRole.PROCESS, 60,
               evidence_id, call.caller)
    if any(token in callee for token in ("evaluate", "validate", "predict", "inference")):
        _merge(candidates, "evaluation", "Evaluation", NodeRole.OUTPUT, 90,
               evidence_id, call.caller)


def _add_fallback_candidate(candidates: dict[str, _Candidate], index: RepositoryIndex,
                            catalog: EvidenceCatalog) -> None:
    for module in index.modules:
        if module.symbols:
            symbol = module.symbols[0]
            _merge(candidates, "repository-code", "Repository code", NodeRole.PROCESS, 40,
                   catalog.for_symbol(module, symbol), symbol.qualified_name)
            return
    raise ValueError("repository contains no parseable Python symbols")


def _merge(candidates: dict[str, _Candidate], key: str, label: str, role: NodeRole,
           order: int, evidence_id: str, symbol: str) -> None:
    candidate = candidates.setdefault(key, _Candidate(key=key, label=label, role=role, order=order))
    candidate.evidence_ids.append(evidence_id)
    candidate.code_symbols.append(symbol)


def _build_nodes(candidates: list[_Candidate]) -> list[Node]:
    nodes: list[Node] = []
    used_ids: set[str] = set()
    for candidate in candidates:
        base_id = _node_id(candidate.key)
        node_id = base_id
        suffix = 2
        while node_id in used_ids:
            node_id = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(node_id)
        nodes.append(Node(
            id=node_id, label=candidate.label, role=candidate.role,
            evidence_ids=_deduplicate(candidate.evidence_ids),
            metadata={"code_symbols": sorted(set(candidate.code_symbols)), "rule": candidate.key},
        ))
    return nodes


def _node_id(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return normalized or "node"


def _humanize(value: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", " ", value).replace("_", " ").strip()


def _deduplicate(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _edge_label(source: NodeRole, target: NodeRole) -> str | None:
    if source == NodeRole.INPUT:
        return "samples"
    if target == NodeRole.MODEL:
        return "batches"
    if target == NodeRole.OUTPUT:
        return "predictions"
    return None
