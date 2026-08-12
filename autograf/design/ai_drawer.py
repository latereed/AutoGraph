"""Constrained AI conversion of a visual plan into self-contained HTML."""

from __future__ import annotations

import base64
import html as html_lib
import json
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from autograf.design.models import VisualDesignDocument
from autograf.design.sketch import SketchLayout
from autograf.json_compat import parse_json_object
from autograf.refinement.models import ProviderCallAudit
from autograf.refinement.openai_provider import _audit, _safe_error
from autograf.schema import FigureDocument


class HtmlDrawing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    html: str = Field(min_length=200, max_length=150_000)
    rationale: str = Field(default="", max_length=1200)


class HtmlDrawingProvider(Protocol):
    last_call: ProviderCallAudit | None

    def draw(self, figure: FigureDocument, design: VisualDesignDocument,
             layout: SketchLayout | None, draft_html: str,
             sketch_path: str | Path | None = None) -> str: ...


class ChromeHtmlScreenshotRenderer:
    def __init__(self, executable: str | Path | None = None) -> None:
        candidates = [
            Path(executable) if executable else None,
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        ]
        discovered = shutil.which("chrome") or shutil.which("msedge")
        if discovered:
            candidates.insert(0, Path(discovered))
        self.executable = next((path for path in candidates if path and path.is_file()), None)

    def render(self, html_path: str | Path, output: str | Path,
               width: int, height: int) -> Path:
        if self.executable is None:
            raise RuntimeError("Chrome or Edge is required for Drawer screenshot feedback")
        source, target = Path(html_path).resolve(), Path(output).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="autograf-chrome-") as profile:
            completed = subprocess.run([
                str(self.executable), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                "--force-device-scale-factor=1", f"--user-data-dir={profile}",
                f"--screenshot={target}", f"--window-size={int(width)},{int(height)}",
                source.as_uri(),
            ], capture_output=True, text=True, timeout=90, check=False)
        if completed.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
            raise RuntimeError(
                f"browser screenshot failed with exit code {completed.returncode}: "
                f"{completed.stderr[-300:]}"
            )
        return target


class OpenAIHtmlDrawingProvider:
    def __init__(self, *, client: Any | None = None, model: str | None = None,
                 api_mode: str | None = None, timeout_seconds: float | None = None) -> None:
        self._client = client
        self.model = model or os.getenv("AUTOGRAF_OPENAI_DRAWER_MODEL", "gpt-5.6-sol")
        self.api_mode = api_mode or os.getenv("AUTOGRAF_OPENAI_DRAWER_API_MODE", os.getenv("AUTOGRAF_OPENAI_API_MODE", "json"))
        self.timeout_seconds = timeout_seconds or float(os.getenv("AUTOGRAF_OPENAI_DRAWER_TIMEOUT", "240"))
        self.base_url = os.getenv("OPENAI_BASE_URL")
        self.last_call: ProviderCallAudit | None = None
        self.last_raw_html: str | None = None
        self.last_rationale: str | None = None

    def draw(self, figure: FigureDocument, design: VisualDesignDocument,
             layout: SketchLayout | None, draft_html: str,
             sketch_path: str | Path | None = None) -> str:
        inputs = ([(Path(sketch_path), "drawing_target_hard")]
                  if sketch_path and Path(sketch_path).is_file() else [])
        return self.draw_with_inputs(figure, design, layout, draft_html, inputs)

    def draw_with_inputs(
        self, figure: FigureDocument, design: VisualDesignDocument,
        layout: SketchLayout | None, draft_html: str,
        image_inputs: list[tuple[str | Path, str]],
    ) -> str:
        client = self._client or self._create_client()
        started = time.perf_counter()
        valid_inputs = [(Path(path), role) for path, role in image_inputs if Path(path).is_file()]
        prompt = _drawer_prompt(figure, design, layout, draft_html)
        if valid_inputs:
            prompt += (
                "\nIMAGE INPUT ROLES IN ORDER: "
                + json.dumps([role for _, role in valid_inputs])
                + ". drawing_target_hard must control geometry and arrangement. "
                  "reference_figure_soft may guide visual language, density, grouping, and "
                  "text/icon patterns, but must not introduce scientific content."
            )
        messages = _messages_with_images(
            prompt, [path for path, _ in valid_inputs], self.api_mode,
        )
        try:
            if self.api_mode == "responses":
                response = client.responses.parse(
                    model=self.model, input=messages, text_format=HtmlDrawing,
                    reasoning={"effort": "none"}, max_output_tokens=20_000, verbosity="low",
                )
                drawing = response.output_parsed
            elif self.api_mode == "chat":
                response = client.chat.completions.parse(
                    model=self.model, messages=messages, response_format=HtmlDrawing,
                    reasoning_effort="none", max_completion_tokens=20_000, verbosity="low",
                )
                drawing = response.choices[0].message.parsed
            else:
                response = client.chat.completions.create(
                    model=self.model, messages=messages,
                    response_format={"type": "json_object"}, reasoning_effort="none",
                    max_completion_tokens=20_000, verbosity="low",
                )
                drawing = HtmlDrawing.model_validate(parse_json_object(response.choices[0].message.content))
            if drawing is None:
                raise RuntimeError("drawer returned no HTML")
            self.last_raw_html = drawing.html
            self.last_rationale = drawing.rationale
            result = validate_drawn_html(drawing.html, figure, design)
            self.last_call = _audit(
                response=response, model=self.model, api_mode=self.api_mode,
                status="completed", attempts=1, started=started,
            )
            return result
        except Exception as exc:
            self.last_call = ProviderCallAudit(
                provider="openai", api_mode=self.api_mode, model_requested=self.model,
                status="error", attempts=1,
                duration_ms=max(0, round((time.perf_counter() - started) * 1000)),
                error=_safe_error(exc),
            )
            raise RuntimeError(f"AI HTML drawing failed: {_safe_error(exc)}") from exc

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

    def review(self, figure: FigureDocument, design: VisualDesignDocument,
               target_path: str | Path, candidate_path: str | Path,
               current_html: str, iteration: int) -> str:
        return self.review_with_inputs(
            figure, design, [(Path(target_path), "drawing_target_hard")],
            candidate_path, current_html, iteration,
        )

    def review_with_inputs(
        self, figure: FigureDocument, design: VisualDesignDocument,
        target_inputs: list[tuple[str | Path, str]], candidate_path: str | Path,
        current_html: str, iteration: int,
    ) -> str:
        client = self._client or self._create_client()
        valid_targets = [
            (Path(path), role) for path, role in target_inputs if Path(path).is_file()
        ]
        roles = [role for _, role in valid_targets]
        prompt = (
            f"Visual revision pass {iteration}. Target image roles in order are {roles}; the last "
            "image is a browser screenshot of the current HTML. A drawing_target_hard image is "
            "authoritative for layout. reference_figure_soft images guide visual language and "
            "information organization without contributing scientific facts. Revise the "
            "complete self-contained HTML so panel geometry, occupied-space ratio, component "
            "placement, grouping, text/icon arrangement, typography hierarchy, and connector "
            "routing match the target much more closely. Remove unjustified empty regions. "
            "Preserve every scientific label, data-component-id, edge direction, and fact. "
            "Return valid json with html and rationale.\n"
            f"Visual Design IR: {design.model_dump_json()}\nCURRENT HTML:\n{current_html}"
        )
        messages = _messages_with_images(
            prompt, [*(path for path, _ in valid_targets), Path(candidate_path)], self.api_mode,
        )
        try:
            if self.api_mode == "responses":
                response = client.responses.parse(
                    model=self.model, input=messages, text_format=HtmlDrawing,
                    reasoning={"effort": "none"}, max_output_tokens=20_000, verbosity="low",
                )
                drawing = response.output_parsed
            elif self.api_mode == "chat":
                response = client.chat.completions.parse(
                    model=self.model, messages=messages, response_format=HtmlDrawing,
                    reasoning_effort="none", max_completion_tokens=20_000, verbosity="low",
                )
                drawing = response.choices[0].message.parsed
            else:
                response = client.chat.completions.create(
                    model=self.model, messages=messages,
                    response_format={"type": "json_object"}, reasoning_effort="none",
                    max_completion_tokens=20_000, verbosity="low",
                )
                drawing = HtmlDrawing.model_validate(
                    parse_json_object(response.choices[0].message.content)
                )
            if drawing is None:
                raise RuntimeError("Drawer reviewer returned no HTML")
            self.last_raw_html = drawing.html
            self.last_rationale = drawing.rationale
            return validate_drawn_html(drawing.html, figure, design)
        except Exception as exc:
            raise RuntimeError(f"AI HTML visual review failed: {_safe_error(exc)}") from exc


def validate_drawn_html(value: str, figure: FigureDocument,
                        design: VisualDesignDocument) -> str:
    result = validate_safe_html(value)
    for component in design.components:
        marker = f'data-component-id="{component.id}"'
        if marker not in result and marker.replace('"', "'") not in result:
            raise ValueError(f"drawer output is missing component ID: {component.id}")
    visible_text = html_lib.unescape(re.sub(r"<[^>]+>", " ", result))
    normalized_text = " ".join(visible_text.split())
    required_labels = [figure.title, *(item.label for item in design.components)]
    missing = [label for label in required_labels if " ".join(label.split()) not in normalized_text]
    if missing:
        raise ValueError(f"drawer output is missing scientific labels: {', '.join(missing[:3])}")
    return result


def validate_safe_html(value: str) -> str:
    result = value.strip()
    if result.startswith("```"):
        result = re.sub(r"^```(?:html)?\s*|\s*```$", "", result, flags=re.IGNORECASE)
    lowered = result.lower()
    if "<html" not in lowered or "</html>" not in lowered:
        raise ValueError("drawer output must be a complete HTML document")
    forbidden = ("<script", "javascript:", "<iframe", "<object", "<embed", "@import")
    remote_resource = re.search(
        r"(?:\b(?:src|href|xlink:href)\s*=\s*['\"]\s*(?:https?:)?//|"
        r"url\(\s*['\"]?\s*(?:https?:)?//)",
        lowered,
    )
    if (any(token in lowered for token in forbidden) or remote_resource
            or re.search(r"\son[a-z]+\s*=", lowered)):
        raise ValueError("drawer output contains scripts, event handlers, or external resources")
    return result


def _drawer_prompt(figure: FigureDocument, design: VisualDesignDocument,
                   layout: SketchLayout | None, draft_html: str) -> str:
    # The local draft contains inert provenance JSON in a script tag. Remove it
    # because generated output deliberately forbids every kind of script tag.
    safe_draft = re.sub(
        r"<script\b[^>]*>.*?</script>", "", draft_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    specification = {
        "title": figure.title,
        "canvas": design.metadata.get("visual_specification", {}),
        "panels": [panel.model_dump(mode="json") for panel in design.brief.panels],
        "components": [component.model_dump(mode="json") for component in design.components],
        "connections": [connection.model_dump(mode="json") for connection in design.connections
                        if connection.visible_by_default],
        "layout": layout.model_dump(mode="json") if layout else None,
    }
    template_path = Path(__file__).with_name("drawer_prompt.md")
    if template_path.is_file():
        template = template_path.read_text(encoding="utf-8")
    else:
        template = (
            "Draw a complete self-contained HTML/SVG scientific figure. Preserve all IDs, labels, "
            "connections, and panel membership. Use the sketch as geometry. No scripts or external resources.\n"
            "SPECIFICATION:\n{{SPECIFICATION}}\nLOCAL HTML STARTING POINT:\n{{DRAFT_HTML}}"
        )
    return template.replace(
        "{{SPECIFICATION}}", json.dumps(specification, ensure_ascii=False, separators=(",", ":")),
    ).replace("{{DRAFT_HTML}}", safe_draft)


def _messages(prompt: str, sketch_path: str | Path | None, api_mode: str) -> list[dict[str, Any]]:
    paths = [Path(sketch_path)] if sketch_path and Path(sketch_path).is_file() else []
    return _messages_with_images(prompt, paths, api_mode)


def _messages_with_images(prompt: str, image_paths: list[Path],
                          api_mode: str) -> list[dict[str, Any]]:
    image_urls = []
    for path in image_paths:
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        image_urls.append(
            f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"
        )
    if not image_urls:
        content: Any = prompt
    elif api_mode == "responses":
        content: Any = [
            {"type": "input_text", "text": prompt},
            *({"type": "input_image", "image_url": url} for url in image_urls),
        ]
    else:
        content = [
            {"type": "text", "text": prompt},
            *({"type": "image_url", "image_url": {"url": url}} for url in image_urls),
        ]
    return [
        {"role": "system", "content": (
            "You are an expert scientific figure visual reviewer. Return only valid json."
        )},
        {"role": "user", "content": content},
    ]
