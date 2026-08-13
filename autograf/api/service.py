"""Application services behind the FastAPI transport."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Callable

from autograf.api.database import Database
from autograf.api.models import GenerateRequest, HtmlManualEditRequest, RefineRequest
from autograf.api.workspace import ProjectWorkspace
from autograf.design import (
    ChromeHtmlScreenshotRenderer,
    OpenAISketchUnderstandingProvider, OpenAIVisualSketchProvider,
    OpenAIHtmlDrawingProvider, build_visual_design, render_html,
)
from autograf.design.ai_drawer import validate_safe_html
from autograf.generation import generate_from_repository
from autograf.planning.ai import OpenAIPlanningProvider, PlanningProvider
from autograf.refinement import refine_figure
from autograf.refinement.openai_provider import OpenAIRefinementProvider
from autograf.refinement.provider import RefinementProvider
from autograf.rendering import render_drawio, render_svg
from autograf.schema import FigureDocument
from autograf.validation import ValidationReport, validate_scientific_structure

ProviderFactory = Callable[[RefineRequest], RefinementProvider]
PlanningProviderFactory = Callable[[GenerateRequest], PlanningProvider]


class AutoGraphService:
    def __init__(self, database: Database, storage_root: Path,
                 provider_factory: ProviderFactory | None = None,
                 planning_provider_factory: PlanningProviderFactory | None = None) -> None:
        self.database = database
        self.storage_root = storage_root
        self.provider_factory = provider_factory or self._default_provider
        self.planning_provider_factory = planning_provider_factory or self._default_planning_provider

    def run_generation(self, job_id: str, project_id: str, figure_id: str,
                       request: GenerateRequest) -> None:
        try:
            project = self.database.get_project(project_id)
            if project is None or not project["repository_path"]:
                raise ValueError("project has no uploaded repository")
            workspace = ProjectWorkspace(self.storage_root, project_id, project["name"])
            output, fingerprints = workspace.prepare_run(job_id, project, request)
            planning_provider = (
                self.planning_provider_factory(request)
                if request.planning_mode in {"ai", "auto"} else None
            )
            visual_sketch_provider = (
                OpenAIVisualSketchProvider(
                    model=request.visual_model, timeout_seconds=request.timeout_seconds,
                )
                if request.visual_mode == "ai_sketch" else None
            )
            has_visual_inputs = bool(project.get("sketch_path") or project.get("reference_path"))
            sketch_understanding_provider = (
                OpenAISketchUnderstandingProvider(
                    model=request.vision_model or request.drawer_model or request.model,
                    api_mode=request.drawer_api_mode or request.api_mode,
                    timeout_seconds=request.timeout_seconds,
                )
                if has_visual_inputs and (
                    request.visual_mode == "ai_sketch" or request.drawer_mode == "ai_html"
                ) else None
            )
            html_drawing_provider = (
                OpenAIHtmlDrawingProvider(
                    model=request.drawer_model,
                    api_mode=request.drawer_api_mode or request.api_mode,
                    timeout_seconds=request.timeout_seconds,
                )
                if request.drawer_mode == "ai_html" else None
            )
            result = generate_from_repository(
                project["repository_path"], output,
                progress=lambda status: self.database.update_job(job_id, status),
                paper_path=project.get("paper_path"),
                template_id=request.template_id, theme_id=request.theme_id,
                planning_mode=request.planning_mode, planning_provider=planning_provider,
                target_figure_type=request.target_figure_type,
                sketch_path=project.get("sketch_path"),
                reference_root=project.get("reference_path"),
                visual_sketch_provider=visual_sketch_provider,
                sketch_understanding_provider=sketch_understanding_provider,
                html_drawing_provider=html_drawing_provider,
                html_screenshot_renderer=(
                    ChromeHtmlScreenshotRenderer() if html_drawing_provider else None
                ),
                resume=True,
            )
            document = FigureDocument.model_validate_json(result.figure_ir.read_text(encoding="utf-8"))
            validation = ValidationReport.model_validate_json(
                result.validation_report.read_text(encoding="utf-8")
            )
            self.database.create_figure(
                figure_id, project_id, document,
                result.planning_source, validation, self._generation_artifacts(result),
                provider_audit=(result.provider_call.model_dump(mode="json")
                                if result.provider_call else None),
            )
            self.database.update_job(
                job_id, "completed", result={
                    "figure_id": figure_id, "version": 1,
                    "planning_source": result.planning_source,
                    "fallback_reason": result.fallback_reason,
                },
            )
            workspace.commit_run(output, fingerprints, completed=True)
        except Exception as exc:
            safe_error = _safe_error(exc)
            if "workspace" in locals() and "output" in locals() and "fingerprints" in locals():
                workspace.commit_run(output, fingerprints, completed=False, error=safe_error)
            self.database.update_job(job_id, "failed", error=safe_error)

    def run_refinement(self, job_id: str, figure_id: str, request: RefineRequest) -> None:
        try:
            figure = self.database.get_figure(figure_id)
            if figure is None:
                raise ValueError("figure not found")
            self.database.update_job(job_id, "refining")
            document = FigureDocument.model_validate(figure["document"])
            provider = self.provider_factory(request)
            project = self.database.get_project(figure["project_id"])
            sketch_path = project.get("sketch_path") if project and request.use_sketch else None
            if request.use_sketch and not sketch_path:
                raise ValueError("no project sketch is available for refinement")
            result = refine_figure(
                document, request.instruction, provider, sketch_path=sketch_path,
            )
            if not result.accepted:
                self.database.update_job(
                    job_id, "failed", error=result.rejection_reason,
                    result={
                        "accepted": False,
                        "provider_call": (result.provider_call.model_dump(mode="json")
                                          if result.provider_call else None),
                    },
                )
                return
            self.database.update_job(job_id, "rendering")
            output = self._job_directory(figure["project_id"], job_id)
            artifacts = self._write_figure_artifacts(result.final_document, output)
            version = self.database.append_version(
                figure_id, result.final_document, "refinement", result.validation,
                artifacts, instruction=request.instruction,
                provider_audit=(result.provider_call.model_dump(mode="json")
                                if result.provider_call else None),
            )
            self._project_workspace(figure["project_id"]).publish_final_artifacts(artifacts)
            self.database.update_job(
                job_id, "completed",
                result={"figure_id": figure_id, "version": version["version"]},
            )
        except Exception as exc:
            self.database.update_job(job_id, "failed", error=_safe_error(exc))

    def save_manual_edit(self, figure_id: str, payload) -> dict:
        figure = self.database.get_figure(figure_id)
        if figure is None:
            raise KeyError(figure_id)
        document = FigureDocument.model_validate(payload.document)
        validation = validate_scientific_structure(document)
        output = self.storage_root / "projects" / figure["project_id"] / "manual-edits"
        artifacts = self._write_figure_artifacts(document, output / f"v{figure['current_version'] + 1}")
        self._project_workspace(figure["project_id"]).publish_final_artifacts(artifacts)
        return self.database.append_version(
            figure_id, document, "manual_edit", validation, artifacts,
            instruction=payload.instruction or "Manual canvas edit",
        )

    def save_manual_html_edit(self, figure_id: str, payload: HtmlManualEditRequest) -> dict:
        figure = self.database.get_figure(figure_id)
        if figure is None:
            raise KeyError(figure_id)
        document = FigureDocument.model_validate(figure["document"])
        sanitized_html = re.sub(
            r"<script\b(?=[^>]*\btype\s*=\s*['\"]application/json['\"])[^>]*>.*?</script>",
            "", payload.html, flags=re.IGNORECASE | re.DOTALL,
        )
        html = validate_safe_html(sanitized_html)
        output = self.storage_root / "projects" / figure["project_id"] / "manual-html-edits" / (
            f"v{figure['current_version'] + 1}"
        )
        artifacts = self._copy_version_artifacts(
            figure_id, figure["current_version"], output, exclude={"html"},
        )
        html_path = output / "figure.html"
        html_path.write_text(html, encoding="utf-8")
        artifacts["html"] = (str(html_path.resolve()), "text/html")
        self._project_workspace(figure["project_id"]).publish_final_artifacts(artifacts)
        return self.database.append_version(
            figure_id, document, "manual_html_edit", validate_scientific_structure(document),
            artifacts, instruction=payload.instruction or "Direct HTML canvas edit",
        )

    def restore_version(self, figure_id: str, version_number: int) -> dict:
        figure = self.database.get_figure(figure_id)
        version = self.database.get_version(figure_id, version_number)
        if figure is None or version is None:
            raise KeyError((figure_id, version_number))
        document = FigureDocument.model_validate(version["document"])
        validation = validate_scientific_structure(document)
        output = self.storage_root / "projects" / figure["project_id"] / "restores" / (
            f"{figure_id}-from-v{version_number}-{figure['current_version'] + 1}"
        )
        artifacts = self._copy_version_artifacts(figure_id, version_number, output)
        if not artifacts:
            artifacts = self._write_figure_artifacts(document, output)
        self._project_workspace(figure["project_id"]).publish_final_artifacts(artifacts)
        return self.database.append_version(
            figure_id, document, "rollback", validation, artifacts,
            instruction=f"Restore version {version_number}",
        )

    def _job_directory(self, project_id: str, job_id: str) -> Path:
        path = self.storage_root / "projects" / project_id / "jobs" / job_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _project_workspace(self, project_id: str) -> ProjectWorkspace:
        project = self.database.get_project(project_id)
        if project is None:
            raise KeyError(project_id)
        return ProjectWorkspace(self.storage_root, project_id, project["name"])

    def _copy_version_artifacts(
        self, figure_id: str, version: int, output: Path,
        exclude: set[str] | None = None,
    ) -> dict[str, tuple[str, str]]:
        """Create an immutable version by copying its real artifact files."""
        output.mkdir(parents=True, exist_ok=True)
        excluded = exclude or set()
        copied: dict[str, tuple[str, str]] = {}
        for artifact in self.database.list_artifacts(figure_id, version):
            format_name = artifact["format"]
            if format_name in excluded:
                continue
            source = Path(artifact["path"])
            if not source.is_file():
                continue
            target = output / source.name
            shutil.copy2(source, target)
            copied[format_name] = (str(target.resolve()), artifact["mime_type"])
        return copied

    @staticmethod
    def _generation_artifacts(result) -> dict[str, tuple[str, str]]:
        artifacts = {
            "svg": (str(result.svg.resolve()), "image/svg+xml"),
            "drawio": (str(result.drawio.resolve()), "application/xml"),
            "json": (str(result.figure_ir.resolve()), "application/json"),
            "visual-design": (str(result.visual_design.resolve()), "application/json"),
            "visual-prompt": (str(result.visual_prompt.resolve()), "text/plain"),
            "reference-search": (str(result.reference_search.resolve()), "application/json"),
            "html": (str(result.html.resolve()), "text/html"),
        }
        if result.visual_sketch is not None and result.visual_sketch.is_file():
            artifacts["visual-sketch"] = (str(result.visual_sketch.resolve()), "image/png")
        if result.sketch_layout is not None and result.sketch_layout.is_file():
            artifacts["sketch-layout"] = (str(result.sketch_layout.resolve()), "application/json")
        if result.drawer_audit is not None and result.drawer_audit.is_file():
            artifacts["drawer-audit"] = (str(result.drawer_audit.resolve()), "application/json")
        for name, path in {
            "paper-map": result.paper_map,
            "repository-map": result.repository_map,
            "code-context": result.code_context,
        }.items():
            if path is not None:
                artifacts[name] = (str(path.resolve()), "application/json")
        return artifacts

    @staticmethod
    def _write_figure_artifacts(document: FigureDocument, output: Path,
                                html_override: str | None = None) -> dict[str, tuple[str, str]]:
        output.mkdir(parents=True, exist_ok=True)
        ir_path = output / "figure-ir.json"
        svg_path = output / "figure.svg"
        drawio_path = output / "figure.drawio"
        html_path = output / "figure.html"
        ir_path.write_text(document.model_dump_json(indent=2), encoding="utf-8")
        render_svg(document, svg_path)
        render_drawio(document, drawio_path)
        render_html(document, build_visual_design(document), output=html_path)
        if html_override is not None:
            html_path.write_text(html_override, encoding="utf-8")
        return {
            "svg": (str(svg_path.resolve()), "image/svg+xml"),
            "drawio": (str(drawio_path.resolve()), "application/xml"),
            "json": (str(ir_path.resolve()), "application/json"),
            "html": (str(html_path.resolve()), "text/html"),
        }

    @staticmethod
    def _default_provider(request: RefineRequest) -> RefinementProvider:
        return OpenAIRefinementProvider(
            model=request.model, api_mode=request.api_mode,
            timeout_seconds=request.timeout_seconds, max_retries=request.max_retries,
        )

    @staticmethod
    def _default_planning_provider(request: GenerateRequest) -> PlanningProvider:
        return OpenAIPlanningProvider(
            model=request.model, api_mode=request.api_mode,
            timeout_seconds=request.timeout_seconds, max_retries=request.max_retries,
        )


def _safe_error(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"[:1000]
