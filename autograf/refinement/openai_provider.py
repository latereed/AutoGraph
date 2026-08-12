"""OpenAI Responses API provider for constrained Figure IR refinement."""

from __future__ import annotations

import os
import json
import time
import base64
import mimetypes
from pathlib import Path
from typing import Any, Callable

from autograf.refinement.models import ProviderCallAudit, RefinementPlan
from autograf.refinement.prompt import RefinementPrompt

DEFAULT_MODEL = "gpt-5.6-sol"
MAX_PLAN_TOKENS = 1000


class OpenAIProviderError(RuntimeError):
    pass


class OpenAIProviderConfigurationError(OpenAIProviderError):
    pass


class OpenAIProviderRefusal(OpenAIProviderError):
    pass


class OpenAIRefinementProvider:
    def __init__(
        self,
        *,
        client: Any | None = None,
        model: str | None = None,
        base_url: str | None = None,
        api_mode: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self.model = model or os.getenv("AUTOGRAF_OPENAI_MODEL", DEFAULT_MODEL)
        self.base_url = base_url or os.getenv("OPENAI_BASE_URL")
        self.api_mode = api_mode or os.getenv("AUTOGRAF_OPENAI_API_MODE", "responses")
        if self.api_mode not in {"responses", "chat", "json"}:
            raise ValueError("api_mode must be 'responses', 'chat', or 'json'")
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds is not None
            else _env_float("AUTOGRAF_OPENAI_TIMEOUT", 60.0)
        )
        self.max_retries = max_retries if max_retries is not None else _env_int("AUTOGRAF_OPENAI_MAX_RETRIES", 2)
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        self._sleeper = sleeper
        self.last_call: ProviderCallAudit | None = None

    def create_plan(self, prompt: RefinementPrompt) -> RefinementPlan:
        client = self._client or self._create_client()
        started = time.perf_counter()
        attempts = 0
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            attempts = attempt + 1
            try:
                response = self._request(client, prompt)
                refusal = _extract_refusal(response, self.api_mode)
                if refusal:
                    self.last_call = _audit(
                        response=response, model=self.model, api_mode=self.api_mode,
                        status="refused",
                        attempts=attempts, started=started, error=refusal,
                    )
                    raise OpenAIProviderRefusal(f"OpenAI refused the refinement request: {refusal}")
                plan = _parsed_plan(response, self.api_mode)
                if plan is None:
                    status = getattr(response, "status", "unknown")
                    raise OpenAIProviderError(
                        f"OpenAI returned no parsed refinement plan (status={status})"
                    )
                self.last_call = _audit(
                    response=response, model=self.model, api_mode=self.api_mode,
                    status="completed",
                    attempts=attempts, started=started,
                )
                return RefinementPlan.model_validate(plan)
            except OpenAIProviderRefusal:
                raise
            except Exception as exc:
                last_error = exc
                if attempt >= self.max_retries or not _is_retryable(exc):
                    self.last_call = ProviderCallAudit(
                        provider="openai", api_mode=self.api_mode,
                        model_requested=self.model, status="error",
                        attempts=attempts, duration_ms=_elapsed_ms(started),
                        error=_safe_error(exc),
                    )
                    raise OpenAIProviderError(
                        f"OpenAI refinement failed after {attempts} attempt(s): {_safe_error(exc)}"
                    ) from exc
                self._sleeper(min(4.0, 0.5 * (2 ** attempt)))
        raise OpenAIProviderError(str(last_error))

    def _create_client(self):
        if not os.getenv("OPENAI_API_KEY"):
            error = "OPENAI_API_KEY is not set"
            self.last_call = ProviderCallAudit(
                provider="openai", api_mode=self.api_mode,
                model_requested=self.model, status="error",
                attempts=1, duration_ms=0, error=error,
            )
            raise OpenAIProviderConfigurationError(error)
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise OpenAIProviderConfigurationError(
                'OpenAI SDK is not installed; run: python -m pip install -e ".[openai]"'
            ) from exc
        options = {
            "api_key": os.environ["OPENAI_API_KEY"],
            "timeout": self.timeout_seconds,
            "max_retries": 0,
        }
        if self.base_url:
            options["base_url"] = self.base_url
        return OpenAI(**options)

    def _request(self, client: Any, prompt: RefinementPrompt):
        user_text = prompt.user
        if self.api_mode == "json":
            user_text = json.dumps({
                "request": json.loads(prompt.user),
                "response_schema": prompt.response_schema,
            }, ensure_ascii=False, separators=(",", ":"))
        user_content: Any = user_text
        if prompt.sketch_path:
            image_url = _image_data_url(Path(prompt.sketch_path))
            if self.api_mode == "responses":
                user_content = [
                    {"type": "input_text", "text": user_text},
                    {"type": "input_image", "image_url": image_url},
                ]
            else:
                user_content = [
                    {"type": "text", "text": user_text},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ]
        messages = [
            {"role": "system", "content": prompt.system},
            {"role": "user", "content": user_content},
        ]
        if self.api_mode == "chat":
            return client.chat.completions.parse(
                model=self.model, messages=messages,
                response_format=RefinementPlan,
                reasoning_effort="none", max_completion_tokens=MAX_PLAN_TOKENS,
                verbosity="low",
            )
        if self.api_mode == "json":
            return client.chat.completions.create(
                model=self.model,
                messages=messages,
                response_format={"type": "json_object"},
                reasoning_effort="none", max_completion_tokens=MAX_PLAN_TOKENS,
                verbosity="low",
            )
        return client.responses.parse(
            model=self.model, input=messages, text_format=RefinementPlan,
            reasoning={"effort": "none"}, max_output_tokens=MAX_PLAN_TOKENS,
            verbosity="low",
        )


def _audit(*, response: Any, model: str, api_mode: str, status: str, attempts: int,
           started: float, error: str | None = None) -> ProviderCallAudit:
    usage = getattr(response, "usage", None)
    output_details = (
        getattr(usage, "output_tokens_details", None)
        or getattr(usage, "completion_tokens_details", None)
    )
    input_details = (
        getattr(usage, "input_tokens_details", None)
        or getattr(usage, "prompt_tokens_details", None)
    )
    return ProviderCallAudit(
        provider="openai", api_mode=api_mode, model_requested=model,
        model_returned=getattr(response, "model", None),
        response_id=getattr(response, "id", None), status=status,
        attempts=attempts, duration_ms=_elapsed_ms(started),
        input_tokens=(getattr(usage, "input_tokens", None)
                      or getattr(usage, "prompt_tokens", None)),
        output_tokens=(getattr(usage, "output_tokens", None)
                       or getattr(usage, "completion_tokens", None)),
        total_tokens=getattr(usage, "total_tokens", None),
        reasoning_tokens=getattr(output_details, "reasoning_tokens", None),
        cached_tokens=getattr(input_details, "cached_tokens", None),
        error=error,
    )


def _extract_refusal(response: Any, api_mode: str) -> str | None:
    if api_mode in {"chat", "json"}:
        choices = getattr(response, "choices", []) or []
        if choices:
            return getattr(choices[0].message, "refusal", None)
        return None
    for item in getattr(response, "output", []) or []:
        if getattr(item, "type", None) != "message":
            continue
        for content in getattr(item, "content", []) or []:
            if getattr(content, "type", None) == "refusal":
                return getattr(content, "refusal", None) or "request refused"
    return None


def _parsed_plan(response: Any, api_mode: str):
    if api_mode == "chat":
        choices = getattr(response, "choices", []) or []
        return getattr(choices[0].message, "parsed", None) if choices else None
    if api_mode == "json":
        choices = getattr(response, "choices", []) or []
        content = getattr(choices[0].message, "content", None) if choices else None
        return RefinementPlan.model_validate_json(content) if content else None
    return getattr(response, "output_parsed", None)


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    if type(exc).__name__ in {
        "APITimeoutError", "APIConnectionError", "RateLimitError", "InternalServerError",
    }:
        return True
    status = getattr(exc, "status_code", None)
    return status == 429 or (isinstance(status, int) and status >= 500)


def _safe_error(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"[:500]


def _elapsed_ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1000))


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    return float(value) if value else default


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    return int(value) if value else default


def _image_data_url(path: Path) -> str:
    if not path.is_file():
        raise ValueError("sketch image is missing")
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"
