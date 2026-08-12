"""Reference retrieval and optional visual-sketch generation boundary."""

from __future__ import annotations

import base64
import json
import os
import urllib.request
from contextlib import ExitStack
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from autograf.design.models import ReferenceRecord, VisualBrief, VisualDesignDocument


class ReferenceSearchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    references: list[ReferenceRecord] = Field(default_factory=list, max_length=20)
    query_terms: list[str] = Field(default_factory=list, max_length=40)


class VisualSketchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str
    model: str
    prompt: str
    reference_ids: list[str] = Field(default_factory=list, max_length=20)


class VisualSketchProvider(Protocol):
    def generate(self, prompt: str, output: str | Path, references: list[ReferenceRecord],
                 visual_specification: dict[str, Any] | None = None) -> VisualSketchResult: ...


class LocalReferenceRetriever:
    """Search a local, license-aware reference folder without sending files out."""

    _IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".svg"}

    def search(self, root: str | Path, design: VisualDesignDocument, limit: int = 8) -> ReferenceSearchResult:
        root_path = Path(root).resolve()
        if not root_path.is_dir():
            return ReferenceSearchResult()
        terms = _query_terms(design.brief)
        scored: list[tuple[float, ReferenceRecord]] = []
        for path in root_path.rglob("*"):
            if path.suffix.lower() not in self._IMAGE_EXTENSIONS:
                continue
            metadata = _read_sidecar(path)
            text = " ".join([path.stem, metadata.get("title", ""), metadata.get("caption", ""), metadata.get("figure_type", "")]).lower()
            score = sum(1 for term in terms if term in text) / max(1, len(terms))
            scored.append((score, ReferenceRecord(
                id=f"ref-{path.stem}", local_path=str(path), source_url=metadata.get("source_url"),
                title=metadata.get("title"), caption=metadata.get("caption"),
                figure_type=metadata.get("figure_type"), license=metadata.get("license"), similarity=score,
            )))
        scored.sort(key=lambda item: (-item[0], item[1].id))
        return ReferenceSearchResult(references=[item for _, item in scored[:limit]], query_terms=terms)


class StaticVisualSketchProvider:
    def __init__(self, source: str | Path, model: str = "static") -> None:
        self.source = str(Path(source).resolve())
        self.model = model

    def generate(self, prompt: str, output: str | Path, references: list[ReferenceRecord],
                 visual_specification: dict[str, Any] | None = None) -> VisualSketchResult:
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path(self.source).read_bytes())
        return VisualSketchResult(path=str(target), model=self.model, prompt=prompt,
                                  reference_ids=[item.id for item in references])


class OpenAIVisualSketchProvider:
    def __init__(self, *, client: Any | None = None, model: str | None = None,
                 timeout_seconds: float | None = None) -> None:
        self._client = client
        configured_model = model or os.getenv("AUTOGRAF_OPENAI_IMAGE_MODEL", "gpt-image-2")
        self.model = _normalize_image_model(configured_model)
        self.timeout_seconds = timeout_seconds or float(os.getenv("AUTOGRAF_OPENAI_IMAGE_TIMEOUT", "240"))

    def generate(self, prompt: str, output: str | Path, references: list[ReferenceRecord],
                 visual_specification: dict[str, Any] | None = None) -> VisualSketchResult:
        client = self._client or self._create_client()
        # Keep compatible-gateway requests to the common Images API fields.
        # The generated sketch is layout guidance, so fixed quality and size
        # extensions are unnecessary and can make proxy routing less reliable.
        try:
            request: dict[str, Any] = {"model": self.model, "prompt": prompt}
            if visual_specification and visual_specification.get("sketch_size"):
                request["size"] = visual_specification["sketch_size"]
            raster_references = [
                Path(item.local_path) for item in references
                if item.local_path and Path(item.local_path).suffix.lower() in {
                    ".png", ".jpg", ".jpeg", ".webp",
                } and Path(item.local_path).is_file()
            ][:4]
            if raster_references:
                request["prompt"] = (
                    f"{prompt}\nUse the attached reference image(s) only for visual language: "
                    "panel composition, spacing, numbering, typography hierarchy, icon density, "
                    "arrow rhythm, and color balance. Do not copy their scientific content or labels."
                )
                with ExitStack() as stack:
                    images = [stack.enter_context(path.open("rb")) for path in raster_references]
                    response = client.images.edit(image=images, **request)
            else:
                response = client.images.generate(**request)
        except Exception as exc:
            raise RuntimeError(_image_generation_error(self.model, exc)) from exc
        item = response.data[0]
        target = Path(output)
        target.parent.mkdir(parents=True, exist_ok=True)
        if getattr(item, "b64_json", None):
            target.write_bytes(base64.b64decode(item.b64_json))
        elif getattr(item, "url", None):
            try:
                target.write_bytes(_download_generated_image(item.url, timeout=60))
            except Exception as exc:
                host = urlsplit(item.url).hostname or "unknown image host"
                raise RuntimeError(
                    f"image was generated but downloading it from {host} failed: {exc}"
                ) from exc
        else:
            raise RuntimeError("image provider returned neither b64_json nor url")
        return VisualSketchResult(path=str(target), model=self.model, prompt=prompt,
                                  reference_ids=[item.id for item in references])

    def _create_client(self):
        if not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY is not set")
        from openai import OpenAI
        options: dict[str, Any] = {
            "api_key": os.environ["OPENAI_API_KEY"], "timeout": self.timeout_seconds,
            "max_retries": 0,
        }
        if os.getenv("OPENAI_BASE_URL"):
            options["base_url"] = os.environ["OPENAI_BASE_URL"]
        return OpenAI(**options)


def _normalize_image_model(model: str) -> str:
    value = model.strip()
    if not value:
        return "gpt-image-2"
    return value


def _download_generated_image(url: str, *, timeout: float) -> bytes:
    headers = {
        "Accept": "image/png,image/jpeg,image/webp,image/*;q=0.8,*/*;q=0.5",
        "User-Agent": "Mozilla/5.0 AutoGraph/0.1",
    }
    image_origin = urlsplit(url)
    api_origin = urlsplit(os.getenv("OPENAI_BASE_URL", ""))
    same_api_origin = (
        image_origin.scheme == api_origin.scheme
        and image_origin.hostname == api_origin.hostname
        and image_origin.port == api_origin.port
    )
    api_key = os.getenv("OPENAI_API_KEY")
    if same_api_origin and api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(url, headers=headers, method="GET")
    return urllib.request.urlopen(request, timeout=timeout).read()


def _image_generation_error(model: str, exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    body = getattr(exc, "body", None)
    error = body.get("error", body) if isinstance(body, dict) else {}
    code = str(error.get("code", "")).upper() if isinstance(error, dict) else ""
    base_url = os.getenv("OPENAI_BASE_URL", "").lower()
    if status == 404 and (code == "NOT_FOUND" or "xi-ai.cn" in base_url):
        if "xi-ai.cn" in base_url:
            return (
                f"Image model {model!r} is not available to this Xi-Api key's provider group. "
                "Open Xi-Api Token Management, edit the key, and select a group that includes "
                f"{model!r}; or enter another image model available to that group."
            )
        return f"Image model {model!r} is not available to the configured API key or provider group."
    return f"image generation failed for model {model!r} via the OpenAI-compatible Images API: {exc}"


def build_visual_sketch_prompt(design: VisualDesignDocument, references: list[ReferenceRecord]) -> str:
    brief: VisualBrief = design.brief
    reference_text = "\n".join(
        f"- {item.id}: {item.figure_type or 'scientific figure'}; {item.caption or item.title or 'no caption'}"
        for item in references
    ) or "- No external reference; use restrained publication-style composition."
    return f"""Create a low-detail composition sketch for a scientific paper figure.
This is a layout reference for a later deterministic SVG renderer, not the final figure.
Do not invent scientific labels, equations, or fine text. Use neutral placeholder marks.
Preserve the requested panels, hierarchy, branches, and feedback loops.

Story: {brief.story}
Figure type: {brief.figure_type}
Visual specification: {json.dumps(brief.constraints.get('visual_specification'), ensure_ascii=False)}
Panels: {json.dumps([panel.model_dump(mode='json') for panel in brief.panels], ensure_ascii=False)}
Main path nodes: {', '.join(brief.main_path_node_ids)}
Secondary nodes: {', '.join(brief.secondary_node_ids[:20])}
Visual emphasis: {', '.join(brief.emphasis[:12])}
Reference cues:\n{reference_text}
Use a white background, clear whitespace, and 2-4 restrained color regions.
Follow the supplied visual specification exactly, including its expected aspect ratio,
panel arrangement, reading direction, and feedback-lane strategy."""


def _query_terms(brief: VisualBrief) -> list[str]:
    text = " ".join([brief.story, brief.figure_type, *brief.emphasis, *[panel.label for panel in brief.panels]])
    return sorted({token.lower() for token in text.replace("_", " ").split() if len(token) > 3})[:40]


def _read_sidecar(path: Path) -> dict[str, str]:
    sidecar = path.with_suffix(".json")
    if not sidecar.is_file():
        return {}
    try:
        value = json.loads(sidecar.read_text(encoding="utf-8"))
        return {str(key): str(item) for key, item in value.items() if isinstance(item, (str, int, float))}
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
