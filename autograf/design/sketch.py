"""Convert an optional composition sketch into structured layout hints."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from autograf.design.models import VisualDesignDocument
from autograf.json_compat import parse_json_object


class SketchModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PanelPlacement(SketchModel):
    panel_id: str
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)


class ComponentPlacement(SketchModel):
    component_id: str
    panel_id: str
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)


class SketchLayout(SketchModel):
    canvas_aspect_ratio: float = Field(gt=0.2, le=5)
    panels: list[PanelPlacement] = Field(default_factory=list, max_length=12)
    components: list[ComponentPlacement] = Field(default_factory=list, max_length=100)
    rationale: str = Field(min_length=1, max_length=1200)
    authority: Literal["hard", "soft", "mixed"] = "soft"
    primary_component_budget: int = Field(default=8, ge=1, le=30)
    supporting_component_budget: int = Field(default=6, ge=0, le=30)
    information_density: Literal["low", "moderate", "high"] = "moderate"
    text_icon_arrangement: str = Field(default="balanced", min_length=1, max_length=400)
    layout_directives: list[str] = Field(default_factory=list, max_length=20)


class SketchUnderstandingProvider(Protocol):
    def analyze(self, sketch_path: str | Path, design: VisualDesignDocument) -> SketchLayout: ...


class StaticSketchUnderstandingProvider:
    def __init__(self, layout: SketchLayout) -> None:
        self.layout = layout

    def analyze(self, sketch_path: str | Path, design: VisualDesignDocument) -> SketchLayout:
        return self.layout


class OpenAISketchUnderstandingProvider:
    def __init__(self, *, client: Any | None = None, model: str | None = None,
                 api_mode: str | None = None, timeout_seconds: float | None = None) -> None:
        self._client = client
        self.model = model or os.getenv(
            "AUTOGRAF_OPENAI_VISION_MODEL",
            os.getenv("AUTOGRAF_OPENAI_MODEL", "gpt-5.6-sol"),
        )
        self.base_url = os.getenv("OPENAI_BASE_URL")
        self.api_mode = api_mode or os.getenv("AUTOGRAF_OPENAI_API_MODE", "json")
        self.timeout_seconds = timeout_seconds or float(os.getenv("AUTOGRAF_OPENAI_VISION_TIMEOUT", "180"))

    def analyze(self, sketch_path: str | Path, design: VisualDesignDocument) -> SketchLayout:
        return self.analyze_inputs([(sketch_path, "user_sketch_hard")], design)

    def analyze_inputs(
        self, inputs: list[tuple[str | Path, str]], design: VisualDesignDocument,
    ) -> SketchLayout:
        client = self._client or self._create_client()
        valid_inputs = [(Path(path), role) for path, role in inputs if Path(path).is_file()]
        if not valid_inputs:
            raise ValueError("visual constraint analysis requires at least one image")
        image_urls = [_image_data_url(path) for path, _ in valid_inputs]
        roles = [role for _, role in valid_inputs]
        prompt = _build_sketch_analysis_prompt(design, roles)
        schema = json.dumps(SketchLayout.model_json_schema(), ensure_ascii=False, separators=(",", ":"))
        content = [{"type": "text", "text": f"{prompt}\nReturn valid json. JSON schema: {schema}"},
                   *({"type": "image_url", "image_url": {"url": image_url}}
                     for image_url in image_urls)]
        messages = [{"role": "system", "content": "You are a scientific figure composition analyst. Return only valid json."},
                    {"role": "user", "content": content}]
        try:
            if self.api_mode == "responses":
                response = client.responses.create(
                    model=self.model, input=[
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": [
                            {"type": "input_text", "text": prompt},
                            *({"type": "input_image", "image_url": image_url}
                              for image_url in image_urls),
                        ]},
                    ],
                )
                raw = getattr(response, "output_text", None)
            else:
                # Keep third-party multimodal requests to common Chat fields.
                response = client.chat.completions.create(
                    model=self.model, messages=messages,
                    response_format={"type": "json_object"},
                )
                raw = getattr(response.choices[0].message, "content", None)
        except Exception as exc:
            raise RuntimeError(_sketch_understanding_error(self.model, self.api_mode, exc)) from exc
        if not raw:
            raise RuntimeError("vision model returned no sketch layout")
        return SketchLayout.model_validate(parse_json_object(raw))

    def _create_client(self):
        if not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY is not set")
        from openai import OpenAI
        options: dict[str, Any] = {
            "api_key": os.environ["OPENAI_API_KEY"], "timeout": self.timeout_seconds,
            "max_retries": 0,
        }
        if self.base_url:
            options["base_url"] = self.base_url
        return OpenAI(**options)


def validate_sketch_layout(layout: SketchLayout, design: VisualDesignDocument) -> SketchLayout:
    panel_ids = {panel.id for panel in design.brief.panels}
    component_ids = {component.id for component in design.components}
    if any(item.panel_id not in panel_ids for item in layout.panels):
        raise ValueError("sketch layout references an unknown panel")
    if any(item.component_id not in component_ids or item.panel_id not in panel_ids for item in layout.components):
        raise ValueError("sketch layout references an unknown component or panel")
    return layout


def _build_sketch_analysis_prompt(
    design: VisualDesignDocument, image_roles: list[str] | None = None,
) -> str:
    return (
        "Analyze the supplied visual inputs for planning and design, not merely color style. "
        f"Image roles in order: {image_roles or ['composition_sketch']}. "
        "A user_sketch_hard image is authoritative for panel count, geometry, grouping, ordering, "
        "component-slot pattern, text/icon arrangement, and information density. Reference figures "
        "are soft evidence for those same properties. Do not infer or change scientific facts. "
        "Estimate an explicit primary/supporting component budget so the figure does not become a "
        "card for every implementation detail. "
        "Return normalized coordinates in [0,1]. Use only the supplied panel IDs and component IDs. "
        "Omit unreadable or uncertain components; the deterministic renderer will fill missing placements.\n"
        f"Panels: {[panel.id for panel in design.brief.panels]}\n"
        f"Components: {[component.id for component in design.components]}"
    )


def _image_data_url(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def _sketch_understanding_error(model: str, api_mode: str, exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    base_url = os.getenv("OPENAI_BASE_URL", "").lower()
    if "xi-ai.cn" in base_url and status == 404:
        return (
            f"Vision model {model!r} is not available to this Xi-Api key's provider group. "
            "Choose a multimodal model in the key's group or update the group in Token Management."
        )
    if "xi-ai.cn" in base_url and status == 503:
        return (
            f"Xi-Api could not run multimodal sketch understanding with {model!r} in {api_mode!r} mode. "
            "Confirm that the provider supports image input through this API mode."
        )
    return f"sketch understanding failed for vision model {model!r} in {api_mode!r} mode: {exc}"
