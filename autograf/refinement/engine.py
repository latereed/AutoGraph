"""Refinement orchestration with validation and automatic rollback."""

from autograf.refinement.models import OperationAudit, RefinementResult
from autograf.refinement.patch import RefinementError, apply_refinement_plan
from autograf.refinement.prompt import build_refinement_prompt
from autograf.refinement.provider import RefinementProvider
from autograf.schema import FigureDocument
from autograf.validation import validate_scientific_structure


def refine_figure(
    document: FigureDocument, instruction: str, provider: RefinementProvider,
    sketch_path: str | None = None,
) -> RefinementResult:
    prompt = build_refinement_prompt(document, instruction, sketch_path)
    try:
        plan = provider.create_plan(prompt)
    except Exception as exc:
        report = validate_scientific_structure(document)
        return RefinementResult(
            accepted=False, instruction=instruction, plan=None,
            original_document=document, proposed_document=None, final_document=document,
            validation=report, audit=[], provider_call=getattr(provider, "last_call", None),
            rejection_reason=str(exc),
        )
    audit: list[OperationAudit] = []
    try:
        proposed, audit = apply_refinement_plan(document, plan)
    except RefinementError as exc:
        audit = exc.audit
        report = validate_scientific_structure(document)
        return RefinementResult(
            accepted=False, instruction=instruction, plan=plan,
            original_document=document, proposed_document=None, final_document=document,
            validation=report, audit=audit, rejection_reason=str(exc),
            provider_call=getattr(provider, "last_call", None),
        )
    report = validate_scientific_structure(proposed)
    if not report.valid:
        return RefinementResult(
            accepted=False, instruction=instruction, plan=plan,
            original_document=document, proposed_document=proposed, final_document=document,
            validation=report, audit=audit,
            provider_call=getattr(provider, "last_call", None),
            rejection_reason="proposed figure failed scientific structure validation",
        )
    return RefinementResult(
        accepted=True, instruction=instruction, plan=plan,
        original_document=document, proposed_document=proposed, final_document=proposed,
        validation=report, audit=audit,
        provider_call=getattr(provider, "last_call", None),
    )
