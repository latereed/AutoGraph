"""Stable per-project artifact workspace and resumable stage fingerprints."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SEMANTIC_ARTIFACTS = (
    "repository-index.json", "evidence.json", "paper-index.json", "paper-map.json",
    "repository-map.json", "code-context-selection.json", "alignment-report.json",
    "figure-ir.json", "visual-design.json", "visual-sketch-prompt.txt",
    "reference-search.json",
)
SKETCH_ARTIFACTS = ("visual-sketch.png",)
VISION_ARTIFACTS = ("sketch-layout.json",)
DRAWER_REVIEW_ARTIFACTS = (
    "drawer-pass-0.html", "drawer-pass-0.png", "drawer-pass-1.html", "drawer-pass-1.png",
    "drawer-pass-2.html", "drawer-pass-2.png", "drawer-review.json",
)
DRAWER_ARTIFACTS = ("figure.html", "drawer-audit.json", *DRAWER_REVIEW_ARTIFACTS)
DRAWER_DEBUG_ARTIFACTS = (
    "drawer-audit.json", "drawer-response.html", "drawer-rationale.txt",
    *DRAWER_REVIEW_ARTIFACTS,
)
FINAL_ARTIFACTS = ("figure.html", "figure.svg", "figure.drawio", "validation-report.json")


def workspace_directory_name(project_name: str) -> str:
    """Return a readable Windows-safe directory name without opaque IDs."""
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", project_name).strip().rstrip(". ")
    value = value[:100].rstrip(". ") or "project"
    if value.upper() in {
        "CON", "PRN", "AUX", "NUL", *(f"COM{index}" for index in range(1, 10)),
        *(f"LPT{index}" for index in range(1, 10)),
    }:
        value = f"_{value}"
    return value


class ProjectWorkspace:
    def __init__(self, storage_root: Path, project_id: str,
                 project_name: str | None = None) -> None:
        directory_name = workspace_directory_name(project_name or project_id)
        self.root = storage_root / "workspaces" / directory_name
        legacy = storage_root / "projects" / project_id / "workspace"
        if legacy.is_dir() and not self.root.exists():
            shutil.copytree(legacy, self.root)
        self.inputs = self.root / "inputs"
        self.current = self.root / "current"
        self.runs = self.root / "runs"
        for path in (self.inputs, self.current, self.runs):
            path.mkdir(parents=True, exist_ok=True)

    def prepare_run(self, job_id: str, project: dict[str, Any], request: Any) -> tuple[Path, dict[str, str]]:
        run = self.runs / job_id
        run.mkdir(parents=True, exist_ok=True)
        self._snapshot_inputs(project)
        fingerprints = self._fingerprints(project, request)
        stages = self._read_manifest().get("stages", {})
        if stages.get("semantic") == fingerprints["semantic"]:
            self._copy_existing(self.current, run, SEMANTIC_ARTIFACTS)
        if stages.get("sketch") == fingerprints["sketch"]:
            self._copy_existing(self.current, run, SKETCH_ARTIFACTS)
        if stages.get("vision") == fingerprints["vision"]:
            self._copy_existing(self.current, run, VISION_ARTIFACTS)
        if stages.get("drawer") == fingerprints["drawer"]:
            self._copy_existing(self.current, run, DRAWER_ARTIFACTS)
        return run, fingerprints

    def commit_run(self, run: Path, fingerprints: dict[str, str], *, completed: bool,
                   error: str | None = None) -> None:
        stages: dict[str, str] = {}
        if self._all_valid(run, ("figure-ir.json", "visual-design.json")):
            self._copy_existing(run, self.current, SEMANTIC_ARTIFACTS)
            stages["semantic"] = fingerprints["semantic"]
        if self._all_valid(run, SKETCH_ARTIFACTS):
            self._copy_existing(run, self.current, SKETCH_ARTIFACTS)
            stages["sketch"] = fingerprints["sketch"]
        if self._all_valid(run, VISION_ARTIFACTS):
            self._copy_existing(run, self.current, VISION_ARTIFACTS)
            stages["vision"] = fingerprints["vision"]
        if self._all_valid(run, ("figure.html",)):
            self._copy_existing(run, self.current, DRAWER_ARTIFACTS)
            stages["drawer"] = fingerprints["drawer"]
        if completed:
            self._copy_existing(run, self.current, FINAL_ARTIFACTS)
        if not completed:
            (run / "failure.json").write_text(json.dumps({
                "job_id": run.name, "error": error or "Generation did not complete",
                "recorded_at": datetime.now(timezone.utc).isoformat(),
            }, indent=2, ensure_ascii=False), encoding="utf-8")
            debug = self.root / "failures" / run.name
            self._copy_existing(run, debug, (*DRAWER_DEBUG_ARTIFACTS, "failure.json"))
        manifest = self._read_manifest()
        manifest.update({
            "schema_version": "1.0",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "latest_run": run.name,
            "latest_run_completed": completed,
            "latest_failure": run.name if not completed else manifest.get("latest_failure"),
            "stages": {**manifest.get("stages", {}), **stages},
            "artifacts": sorted(path.name for path in self.current.iterdir() if path.is_file()),
        })
        (self.root / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8",
        )

    def publish_final_artifacts(self, artifacts: dict[str, tuple[str, str]]) -> None:
        names = {"json": "figure-ir.json", "html": "figure.html", "svg": "figure.svg",
                 "drawio": "figure.drawio"}
        for kind, target_name in names.items():
            item = artifacts.get(kind)
            if item and Path(item[0]).is_file():
                shutil.copy2(item[0], self.current / target_name)
        manifest = self._read_manifest()
        manifest.update({
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "artifacts": sorted(path.name for path in self.current.iterdir() if path.is_file()),
        })
        (self.root / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8",
        )

    def _fingerprints(self, project: dict[str, Any], request: Any) -> dict[str, str]:
        semantic = _digest_json({
            "pipeline_schema": "workspace-v2-multimodal-feedback",
            "repository": _digest_path(project.get("repository_path")),
            "paper": _digest_path(project.get("paper_path")),
            "user_sketch": _digest_path(project.get("sketch_path")),
            "reference_figures": _digest_path(project.get("reference_path")),
            "planning_mode": request.planning_mode,
            "planning_model": request.model or os.getenv("AUTOGRAF_OPENAI_MODEL", "__provider_default__"),
            "api_mode": request.api_mode or os.getenv("AUTOGRAF_OPENAI_API_MODE", "responses"),
            "base_url": os.getenv("OPENAI_BASE_URL"), "template": request.template_id,
            "theme": request.theme_id, "figure_type": request.target_figure_type,
        })
        sketch = _digest_json({
            "semantic": semantic, "visual_mode": request.visual_mode,
            "visual_model": request.visual_model or os.getenv("AUTOGRAF_OPENAI_IMAGE_MODEL", "gpt-image-2"),
            "references": _digest_path(project.get("reference_path")),
        })
        vision = _digest_json({
            "sketch": sketch,
            "vision_model": request.vision_model or request.model
            or os.getenv("AUTOGRAF_OPENAI_VISION_MODEL")
            or os.getenv("AUTOGRAF_OPENAI_MODEL", "__provider_default__"),
            "api_mode": request.api_mode or os.getenv("AUTOGRAF_OPENAI_API_MODE", "json"),
        })
        drawer = _digest_json({
            "visual_input": vision,
            "drawer_mode": request.drawer_mode,
            "drawer_model": request.drawer_model
            or os.getenv("AUTOGRAF_OPENAI_DRAWER_MODEL", "gpt-5.6-sol"),
            "drawer_api_mode": request.drawer_api_mode
            or request.api_mode or os.getenv("AUTOGRAF_OPENAI_DRAWER_API_MODE", "json"),
        })
        return {"semantic": semantic, "sketch": sketch, "vision": vision, "drawer": drawer}

    def _snapshot_inputs(self, project: dict[str, Any]) -> None:
        sources: dict[str, str | None] = {
            "paper.pdf": project.get("paper_path"), "user-sketch": project.get("sketch_path"),
        }
        repository = Path(project["repository_path"]) if project.get("repository_path") else None
        if repository:
            archive = _find_ancestor_file(repository, "repository.zip")
            sources["repository.zip"] = str(archive) if archive.is_file() else None
        references = Path(project["reference_path"]) if project.get("reference_path") else None
        if references:
            archive = _find_ancestor_file(references, "references.zip")
            sources["references.zip"] = str(archive) if archive.is_file() else None
        for target_name, source_name in sources.items():
            if not source_name:
                continue
            source = Path(source_name)
            suffix = source.suffix if target_name == "user-sketch" else ""
            target = self.inputs / f"{target_name}{suffix}"
            if source.is_file() and (not target.exists() or _digest_file(source) != _digest_file(target)):
                shutil.copy2(source, target)

    def _read_manifest(self) -> dict[str, Any]:
        path = self.root / "manifest.json"
        if not path.is_file():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    @staticmethod
    def _copy_existing(source: Path, target: Path, names: tuple[str, ...]) -> None:
        target.mkdir(parents=True, exist_ok=True)
        for name in names:
            path = source / name
            if path.is_file():
                shutil.copy2(path, target / name)

    @staticmethod
    def _all_valid(root: Path, names: tuple[str, ...]) -> bool:
        return all((root / name).is_file() and (root / name).stat().st_size > 0 for name in names)


def _digest_json(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _digest_path(value: str | None) -> str | None:
    if not value:
        return None
    path = Path(value)
    if path.is_file():
        return _digest_file(path)
    if path.is_dir():
        digest = hashlib.sha256()
        for child in sorted(item for item in path.rglob("*") if item.is_file()):
            digest.update(child.relative_to(path).as_posix().encode("utf-8"))
            digest.update(_digest_file(child).encode("ascii"))
        return digest.hexdigest()
    return None


def _find_ancestor_file(path: Path, name: str) -> Path:
    for parent in (path, *path.parents):
        candidate = parent / name
        if candidate.is_file():
            return candidate
    return path / name
