"""Visual design contracts and Figure IR to design-brief compilation."""

from autograf.design.compiler import build_visual_design
from autograf.design.models import (
    AssetRequest, DesignComponent, DesignConnection, DesignPanel, ReferenceRecord, VisualBrief,
    VisualDesignDocument,
)
from autograf.design.reference import (
    LocalReferenceRetriever, OpenAIVisualSketchProvider, ReferenceSearchResult,
    StaticVisualSketchProvider, VisualSketchProvider, VisualSketchResult, build_visual_sketch_prompt,
)
from autograf.design.html_renderer import render_html
from autograf.design.sketch import (
    OpenAISketchUnderstandingProvider, SketchLayout, SketchUnderstandingProvider,
    StaticSketchUnderstandingProvider, validate_sketch_layout,
)
from autograf.design.ai_drawer import (
    ChromeHtmlScreenshotRenderer, HtmlDrawing, HtmlDrawingProvider,
    OpenAIHtmlDrawingProvider, validate_drawn_html, validate_safe_html,
)

__all__ = [
    "AssetRequest", "DesignComponent", "DesignConnection", "DesignPanel", "ReferenceRecord",
    "VisualBrief", "VisualDesignDocument", "build_visual_design",
    "LocalReferenceRetriever", "OpenAIVisualSketchProvider", "ReferenceSearchResult",
    "StaticVisualSketchProvider", "VisualSketchProvider", "VisualSketchResult", "build_visual_sketch_prompt",
    "OpenAISketchUnderstandingProvider", "SketchLayout", "SketchUnderstandingProvider",
    "StaticSketchUnderstandingProvider", "render_html", "validate_sketch_layout",
    "ChromeHtmlScreenshotRenderer", "HtmlDrawing", "HtmlDrawingProvider",
    "OpenAIHtmlDrawingProvider", "validate_drawn_html", "validate_safe_html",
]
