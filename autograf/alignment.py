"""Explainable alignment between paper method claims and code-grounded nodes."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from autograf.paper import PaperDocument, paper_tokens
from autograf.schema import EvidenceRef, EvidenceType, FigureDocument


class AlignmentModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimAlignment(AlignmentModel):
    claim_id: str
    node_id: str | None
    score: float
    shared_terms: list[str]


class AlignmentReport(AlignmentModel):
    paper_title: str
    aligned_claims: int
    total_claims: int
    alignments: list[ClaimAlignment]


def align_paper_and_code(
    document: FigureDocument,
    paper: PaperDocument,
    minimum_score: float = 0.2,
) -> tuple[FigureDocument, AlignmentReport]:
    result = document.model_copy(deep=True)
    node_terms = {node.id: _node_terms(node) for node in result.nodes}
    node_by_id = {node.id: node for node in result.nodes}
    alignments: list[ClaimAlignment] = []
    for claim in paper.method_claims:
        claim_terms = paper_tokens(claim.text) | set(claim.keywords)
        candidates = []
        for node_id, terms in node_terms.items():
            shared = sorted(claim_terms & terms)
            score = len(shared) / max(1, len(terms))
            candidates.append((score, len(shared), node_id, shared))
        score, shared_count, node_id, shared = max(candidates, default=(0.0, 0, "", []))
        accepted = shared_count > 0 and score >= minimum_score
        alignments.append(ClaimAlignment(
            claim_id=claim.id, node_id=node_id if accepted else None,
            score=round(score, 3) if accepted else 0.0,
            shared_terms=shared if accepted else [],
        ))
        if not accepted:
            continue
        evidence_id = f"paper-{claim.id}"
        result.evidence.append(EvidenceRef(
            id=evidence_id, type=EvidenceType.PAPER, source=paper.title,
            path=paper.source_path, page=claim.page, section=claim.section,
            quote=claim.text, confidence=min(1.0, 0.6 + score * 0.4),
        ))
        node = node_by_id[node_id]
        node.evidence_ids.append(evidence_id)
        node.metadata.setdefault("paper_claims", []).append(claim.id)
        node.metadata.setdefault("paper_alignment_scores", {})[claim.id] = round(score, 3)
    report = AlignmentReport(
        paper_title=paper.title,
        aligned_claims=sum(item.node_id is not None for item in alignments),
        total_claims=len(alignments), alignments=alignments,
    )
    result.metadata.update({
        "paper_title": paper.title,
        "paper_path": paper.source_path,
        "paper_claims": len(paper.method_claims),
        "aligned_paper_claims": report.aligned_claims,
        "unaligned_paper_claim_ids": [item.claim_id for item in alignments if item.node_id is None],
    })
    return result, report


def _node_terms(node) -> set[str]:
    values = [node.label, str(node.metadata.get("rule", ""))]
    values.extend(str(item) for item in node.metadata.get("code_symbols", []))
    terms = paper_tokens(" ".join(values).replace("_", " ").replace("-", " "))
    aliases = {
        "optimization": "optimizer", "evaluate": "evaluation", "predict": "inference",
        "loading": "data", "samples": "dataset",
    }
    return terms | {aliases[token] for token in terms if token in aliases}
