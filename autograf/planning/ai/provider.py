"""Provider boundary and OpenAI-compatible implementation for initial planning."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import time
from pathlib import Path
from typing import Any, Callable, Protocol

from pydantic import BaseModel

from autograf.json_compat import parse_json_object
from autograf.planning.ai.models import JointFigurePlan
from autograf.planning.ai.context import (
    CodeContextSelection,
    PaperMap,
    StructuredPlanningPrompt,
)
from autograf.planning.ai.prompt import PlanningPrompt
from autograf.refinement.models import ProviderCallAudit
from autograf.refinement.openai_provider import (
    DEFAULT_MODEL,
    OpenAIProviderConfigurationError,
    OpenAIProviderError,
    OpenAIProviderRefusal,
    _audit,
    _extract_refusal,
    _is_retryable,
    _safe_error,
)

MAX_PLAN_TOKENS = 5000


class PlanningProvider(Protocol):
    last_call: ProviderCallAudit | None

    def create_plan(self, prompt: PlanningPrompt) -> JointFigurePlan: ...

    def create_structured(
        self, prompt: StructuredPlanningPrompt, response_model: type[BaseModel],
    ) -> BaseModel: ...


class StaticPlanningProvider:
    def __init__(self, plan: JointFigurePlan) -> None:
        self.plan = plan
        self.last_call: ProviderCallAudit | None = None

    def create_plan(self, prompt: PlanningPrompt) -> JointFigurePlan:
        return self.plan


class OpenAIPlanningProvider:
    def __init__(
        self, *, client: Any | None = None, model: str | None = None,
        base_url: str | None = None, api_mode: str | None = None,
        timeout_seconds: float | None = None, max_retries: int | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self.model = model or os.getenv("AUTOGRAF_OPENAI_MODEL", DEFAULT_MODEL)
        self.base_url = base_url or os.getenv("OPENAI_BASE_URL")
        self.api_mode = api_mode or os.getenv("AUTOGRAF_OPENAI_API_MODE", "responses")
        if self.api_mode not in {"responses", "chat", "json"}:
            raise ValueError("api_mode must be 'responses', 'chat', or 'json'")
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else float(
            os.getenv("AUTOGRAF_OPENAI_PLANNING_TIMEOUT", "420")
        )
        self.max_retries = max_retries if max_retries is not None else int(
            os.getenv("AUTOGRAF_OPENAI_PLANNING_MAX_RETRIES", "1")
        )
        self._sleeper = sleeper
        self.last_call: ProviderCallAudit | None = None

    def create_plan(self, prompt: PlanningPrompt) -> JointFigurePlan:
        return self._create_structured(prompt, JointFigurePlan, normalize_joint_plan=True)

    def create_structured(
        self, prompt: StructuredPlanningPrompt, response_model: type[BaseModel],
    ) -> BaseModel:
        return self._create_structured(prompt, response_model, normalize_joint_plan=False)

    def _create_structured(
        self, prompt: PlanningPrompt | StructuredPlanningPrompt, response_model: type[BaseModel],
        *, normalize_joint_plan: bool,
    ) -> BaseModel:
        client = self._client or self._create_client()
        started = time.perf_counter()
        # Paper Map and code selection are advisory and have deterministic
        # fallbacks in engine.py. Retrying them only delays the final planner.
        retry_count = 0 if isinstance(prompt, StructuredPlanningPrompt) else self.max_retries
        for attempt in range(retry_count + 1):
            attempts = attempt + 1
            try:
                response = self._request(client, prompt, response_model)
                refusal = _extract_refusal(response, self.api_mode)
                if refusal:
                    self.last_call = _audit(
                        response=response, model=self.model, api_mode=self.api_mode,
                        status="refused", attempts=attempts, started=started, error=refusal,
                    )
                    raise OpenAIProviderRefusal(f"OpenAI refused the planning request: {refusal}")
                plan = self._parsed(response, response_model, normalize_joint_plan=normalize_joint_plan)
                if plan is None:
                    raise OpenAIProviderError(f"OpenAI returned no parsed {prompt.stage if hasattr(prompt, 'stage') else 'joint figure'} result")
                self.last_call = _audit(
                    response=response, model=self.model, api_mode=self.api_mode,
                    status="completed", attempts=attempts, started=started,
                )
                return response_model.model_validate(plan)
            except OpenAIProviderRefusal:
                raise
            except Exception as exc:
                if attempt >= retry_count or not _is_retryable(exc):
                    self.last_call = ProviderCallAudit(
                        provider="openai", api_mode=self.api_mode,
                        model_requested=self.model, status="error", attempts=attempts,
                        duration_ms=max(0, round((time.perf_counter() - started) * 1000)),
                        error=_safe_error(exc),
                    )
                    raise OpenAIProviderError(
                        f"OpenAI planning failed after {attempts} attempt(s): {_safe_error(exc)}"
                    ) from exc
                self._sleeper(min(4.0, 0.5 * (2 ** attempt)))
        raise OpenAIProviderError("OpenAI planning failed")

    def _create_client(self):
        if not os.getenv("OPENAI_API_KEY"):
            raise OpenAIProviderConfigurationError("OPENAI_API_KEY is not set")
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise OpenAIProviderConfigurationError(
                'OpenAI SDK is not installed; run: python -m pip install -e ".[openai]"'
            ) from exc
        options: dict[str, Any] = {
            "api_key": os.environ["OPENAI_API_KEY"], "timeout": self.timeout_seconds,
            "max_retries": 0,
        }
        if self.base_url:
            options["base_url"] = self.base_url
        return OpenAI(**options)

    def _request(self, client: Any, prompt: PlanningPrompt | StructuredPlanningPrompt,
                 response_model: type[BaseModel]):
        request_timeout = (
            min(self.timeout_seconds, 90.0)
            if isinstance(prompt, StructuredPlanningPrompt)
            else self.timeout_seconds
        )
        user_content: Any = prompt.user
        image_paths = list(getattr(prompt, "image_paths", []) or [])
        if not image_paths and getattr(prompt, "sketch_path", None):
            image_paths = [prompt.sketch_path]
        if image_paths:
            image_urls = [_image_data_url(Path(path)) for path in image_paths]
            if self.api_mode == "responses":
                user_content = [
                    {"type": "input_text", "text": prompt.user},
                    *({"type": "input_image", "image_url": image_url} for image_url in image_urls),
                ]
            else:
                user_content = [
                    {"type": "text", "text": prompt.user},
                    *({"type": "image_url", "image_url": {"url": image_url}}
                      for image_url in image_urls),
                ]
        messages = [
            {"role": "system", "content": prompt.system},
            {"role": "user", "content": user_content},
        ]
        if self.api_mode == "chat":
            return client.chat.completions.parse(
                model=self.model, messages=messages, response_format=response_model,
                reasoning_effort="none", max_completion_tokens=MAX_PLAN_TOKENS, verbosity="low",
                timeout=request_timeout,
            )
        if self.api_mode == "json":
            schema_instruction = json.dumps(
                {"response_schema": prompt.response_schema}, ensure_ascii=False,
                separators=(",", ":"),
            )
            messages[0]["content"] = (
                f"{prompt.system}\nReturn only a valid json object. "
                f"JSON schema: {schema_instruction}"
            )
            return client.chat.completions.create(
                model=self.model, messages=messages,
                response_format={"type": "json_object"}, reasoning_effort="none",
                max_completion_tokens=MAX_PLAN_TOKENS, verbosity="low",
                timeout=request_timeout,
            )
        return client.responses.parse(
            model=self.model, input=messages, text_format=response_model,
            reasoning={"effort": "none"}, max_output_tokens=MAX_PLAN_TOKENS, verbosity="low",
            timeout=request_timeout,
        )

    def _parsed(self, response: Any, response_model: type[BaseModel], *, normalize_joint_plan: bool):
        if self.api_mode == "chat":
            choices = getattr(response, "choices", []) or []
            if not choices:
                return None
            parsed = getattr(choices[0].message, "parsed", None)
            if parsed is not None:
                return parsed
            content = getattr(choices[0].message, "content", None)
            return _parse_content(content, response_model, normalize_joint_plan) if content else None
        if self.api_mode == "json":
            choices = getattr(response, "choices", []) or []
            content = getattr(choices[0].message, "content", None) if choices else None
            return _parse_content(content, response_model, normalize_joint_plan) if content else None
        parsed = getattr(response, "output_parsed", None)
        if parsed is not None:
            return parsed
        content = getattr(response, "output_text", None)
        return _parse_content(content, response_model, normalize_joint_plan) if content else None


def _image_data_url(path: Path) -> str:
    if not path.is_file():
        raise ValueError("sketch image is missing")
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _validated_plan(content: str | dict) -> JointFigurePlan:
    payload = parse_json_object(content)
    alignments = []
    inconsistencies = list(payload.get("inconsistencies") or [])
    for alignment in payload.get("alignments") or []:
        paper_ids = alignment.get("paper_evidence_ids") or []
        code_ids = alignment.get("code_evidence_ids") or []
        if paper_ids and code_ids:
            alignments.append(alignment)
            continue
        if not paper_ids and not code_ids:
            continue
        rationale = alignment.get("rationale") or "The model found no evidence-backed counterpart."
        if paper_ids:
            message = f"Paper claim has no matching code implementation: {rationale}"
        else:
            message = f"Code component has no matching paper description: {rationale}"
        inconsistencies.append({
            "severity": "warning",
            "paper_evidence_ids": paper_ids,
            "code_evidence_ids": code_ids,
            "message": message[:600],
            "suggestion": "Review whether the implementation or paper description is incomplete.",
        })
    payload["alignments"] = alignments
    payload["inconsistencies"] = inconsistencies
    return JointFigurePlan.model_validate(payload)


def _parse_content(content: str | dict, response_model: type[BaseModel], normalize_joint_plan: bool):
    if normalize_joint_plan:
        return _validated_plan(content)
    payload = parse_json_object(content)
    payload = _normalize_auxiliary_payload(payload, response_model)
    return response_model.model_validate(payload)


def _normalize_auxiliary_payload(
    payload: dict, response_model: type[BaseModel],
) -> dict:
    """Bound advisory AI output before strict Pydantic validation.

    Paper Map and code selection only compress context for the final planner. A
    verbose gateway response should not abort the job merely because it exceeds
    their prompt budgets; semantic/evidence validation still runs in engine.py.
    """
    normalized = dict(payload)
    if response_model is PaperMap:
        if isinstance(normalized.get("stages"), list):
            normalized["stages"] = normalized["stages"][:12]
        if isinstance(normalized.get("items"), list):
            normalized["items"] = normalized["items"][:40]
    elif response_model is CodeContextSelection:
        if isinstance(normalized.get("selected_evidence_ids"), list):
            normalized["selected_evidence_ids"] = normalized["selected_evidence_ids"][:160]
        if isinstance(normalized.get("unmatched_paper_evidence_ids"), list):
            normalized["unmatched_paper_evidence_ids"] = normalized[
                "unmatched_paper_evidence_ids"
            ][:40]
    return normalized
