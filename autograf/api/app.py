"""FastAPI application factory for the AutoGraph local service."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, File, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from autograf.api.database import Database
from autograf.api.models import (
    FigureSummary,
    FigureView,
    GenerateRequest,
    HtmlManualEditRequest,
    ManualEditRequest,
    JobView,
    ProjectCreate,
    ProjectView,
    RefineRequest,
    VersionSummary,
    VersionView,
)
from autograf.api.service import AutoGraphService, PlanningProviderFactory, ProviderFactory
from autograf.api.storage import ArchiveError, extract_repository_zip
from autograf.paper import extract_paper
from autograf.presets import preset_catalog


@dataclass(frozen=True)
class ApiSettings:
    storage_root: Path = Path(".autograf-data")
    max_upload_bytes: int = 50 * 1024 * 1024
    cors_origins: tuple[str, ...] = (
        "http://127.0.0.1:3000", "http://localhost:3000",
        "http://127.0.0.1:3001", "http://localhost:3001",
    )

    @property
    def database_path(self) -> Path:
        return self.storage_root / "autograf.sqlite3"


class ApiFailure(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def create_app(
    settings: ApiSettings | None = None,
    provider_factory: ProviderFactory | None = None,
    planning_provider_factory: PlanningProviderFactory | None = None,
) -> FastAPI:
    settings = settings or ApiSettings()
    settings.storage_root.mkdir(parents=True, exist_ok=True)
    database = Database(settings.database_path)
    database.initialize()
    service = AutoGraphService(
        database, settings.storage_root, provider_factory, planning_provider_factory,
    )
    app = FastAPI(title="AutoGraph API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.database = database
    app.state.service = service
    app.state.settings = settings

    @app.exception_handler(ApiFailure)
    async def api_failure_handler(request: Request, exc: ApiFailure) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content={"error": {"code": exc.code, "message": exc.message}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=jsonable_encoder({"error": {
                "code": "validation_error",
                "message": "Request validation failed",
                "details": exc.errors(),
            }}),
        )

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/presets")
    def presets() -> dict:
        return preset_catalog()

    @app.post("/projects", response_model=ProjectView, status_code=201)
    def create_project(payload: ProjectCreate) -> dict:
        name = payload.name.strip()
        if any(item["name"].casefold() == name.casefold() for item in database.list_projects()):
            raise ApiFailure(409, "project_name_exists", "A project with this name already exists")
        return database.create_project(str(uuid4()), name)

    @app.get("/projects", response_model=list[ProjectView])
    def list_projects() -> list[dict]:
        return database.list_projects()

    @app.get("/projects/{project_id}", response_model=ProjectView)
    def get_project(project_id: str) -> dict:
        return _required(database.get_project(project_id), "project_not_found", "Project not found")

    @app.post("/projects/{project_id}/repositories", response_model=ProjectView)
    async def upload_repository(project_id: str, file: UploadFile = File(...)) -> dict:
        _required(database.get_project(project_id), "project_not_found", "Project not found")
        if not file.filename or not file.filename.lower().endswith(".zip"):
            raise ApiFailure(415, "unsupported_archive", "Repository upload must be a ZIP file")
        upload_id = str(uuid4())
        base = settings.storage_root / "projects" / project_id / "repositories" / upload_id
        archive = base / "repository.zip"
        archive.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with archive.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    output.close()
                    archive.unlink(missing_ok=True)
                    raise ApiFailure(413, "archive_too_large", "Repository archive exceeds upload limit")
                output.write(chunk)
        try:
            repository = extract_repository_zip(archive, base / "source")
        except ArchiveError as exc:
            raise ApiFailure(400, "invalid_archive", str(exc)) from exc
        return database.set_repository_path(project_id, str(repository.resolve()))

    @app.post("/projects/{project_id}/paper", response_model=ProjectView)
    async def upload_paper(project_id: str, file: UploadFile = File(...)) -> dict:
        _required(database.get_project(project_id), "project_not_found", "Project not found")
        if not file.filename or not file.filename.lower().endswith(".pdf"):
            raise ApiFailure(415, "unsupported_paper", "Paper upload must be a PDF file")
        destination = settings.storage_root / "projects" / project_id / "paper" / "paper.pdf"
        destination.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with destination.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    output.close()
                    destination.unlink(missing_ok=True)
                    raise ApiFailure(413, "paper_too_large", "Paper PDF exceeds upload limit")
                output.write(chunk)
        if destination.read_bytes()[:5] != b"%PDF-":
            destination.unlink(missing_ok=True)
            raise ApiFailure(400, "invalid_pdf", "Uploaded file is not a valid PDF")
        try:
            extract_paper(destination)
        except Exception as exc:
            destination.unlink(missing_ok=True)
            raise ApiFailure(400, "invalid_pdf", f"Unable to parse PDF: {exc}") from exc
        return database.set_paper_path(project_id, str(destination.resolve()))

    @app.post("/projects/{project_id}/sketch", response_model=ProjectView)
    async def upload_sketch(project_id: str, file: UploadFile = File(...)) -> dict:
        _required(database.get_project(project_id), "project_not_found", "Project not found")
        suffix = Path(file.filename or "").suffix.lower()
        formats = {".png": "png", ".jpg": "jpg", ".jpeg": "jpg", ".webp": "webp"}
        if suffix not in formats:
            raise ApiFailure(415, "unsupported_sketch", "Sketch must be PNG, JPEG, or WebP")
        destination = settings.storage_root / "projects" / project_id / "sketch" / f"layout{suffix}"
        destination.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with destination.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    output.close()
                    destination.unlink(missing_ok=True)
                    raise ApiFailure(413, "sketch_too_large", "Sketch image exceeds upload limit")
                output.write(chunk)
        signatures = {"png": b"\x89PNG\r\n\x1a\n", "jpg": b"\xff\xd8\xff", "webp": b"RIFF"}
        if not destination.read_bytes()[:12].startswith(signatures[formats[suffix]]):
            destination.unlink(missing_ok=True)
            raise ApiFailure(400, "invalid_sketch", "Uploaded file is not a valid image")
        return database.set_sketch_path(project_id, str(destination.resolve()))

    @app.post("/projects/{project_id}/references", response_model=ProjectView)
    async def upload_references(project_id: str, file: UploadFile = File(...)) -> dict:
        _required(database.get_project(project_id), "project_not_found", "Project not found")
        if not file.filename or not file.filename.lower().endswith(".zip"):
            raise ApiFailure(415, "unsupported_archive", "Reference upload must be a ZIP file")
        upload_id = str(uuid4())
        base = settings.storage_root / "projects" / project_id / "references" / upload_id
        archive = base / "references.zip"
        archive.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with archive.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    output.close()
                    archive.unlink(missing_ok=True)
                    raise ApiFailure(413, "archive_too_large", "Reference archive exceeds upload limit")
                output.write(chunk)
        try:
            references = extract_repository_zip(archive, base / "source", max_files=500)
        except ArchiveError as exc:
            raise ApiFailure(400, "invalid_archive", str(exc)) from exc
        if not any(path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".svg"}
                   for path in references.rglob("*")):
            raise ApiFailure(400, "reference_images_required", "Reference archive contains no supported images")
        return database.set_reference_path(project_id, str(references.resolve()))

    @app.post("/projects/{project_id}/generate", response_model=JobView, status_code=202)
    def generate(project_id: str, background_tasks: BackgroundTasks,
                 payload: GenerateRequest | None = None) -> dict:
        project = _required(
            database.get_project(project_id), "project_not_found", "Project not found",
        )
        if not project["repository_path"]:
            raise ApiFailure(409, "repository_required", "Upload a repository before generation")
        job_id, figure_id = str(uuid4()), str(uuid4())
        job = database.create_job(job_id, "generate", project_id, figure_id)
        background_tasks.add_task(
            service.run_generation, job_id, project_id, figure_id, payload or GenerateRequest(),
        )
        return job

    @app.get("/jobs/{job_id}", response_model=JobView)
    def get_job(job_id: str) -> dict:
        return _required(database.get_job(job_id), "job_not_found", "Job not found")

    @app.get("/projects/{project_id}/figures", response_model=list[FigureSummary])
    def list_figures(project_id: str) -> list[dict]:
        _required(database.get_project(project_id), "project_not_found", "Project not found")
        return database.list_project_figures(project_id)

    @app.get("/figures/{figure_id}", response_model=FigureView)
    def get_figure(figure_id: str) -> dict:
        return _required(database.get_figure(figure_id), "figure_not_found", "Figure not found")

    @app.post("/figures/{figure_id}/refine", response_model=JobView, status_code=202)
    def refine(figure_id: str, payload: RefineRequest,
               background_tasks: BackgroundTasks) -> dict:
        figure = _required(database.get_figure(figure_id), "figure_not_found", "Figure not found")
        job_id = str(uuid4())
        job = database.create_job(job_id, "refine", figure["project_id"], figure_id)
        background_tasks.add_task(service.run_refinement, job_id, figure_id, payload)
        return job

    @app.post("/figures/{figure_id}/manual-edit", response_model=VersionView)
    def manual_edit(figure_id: str, payload: ManualEditRequest) -> dict:
        try:
            return service.save_manual_edit(figure_id, payload)
        except KeyError as exc:
            raise ApiFailure(404, "figure_not_found", "Figure not found") from exc
        except ValueError as exc:
            raise ApiFailure(422, "invalid_figure_ir", str(exc)) from exc

    @app.post("/figures/{figure_id}/manual-html-edit", response_model=VersionView)
    def manual_html_edit(figure_id: str, payload: HtmlManualEditRequest) -> dict:
        try:
            return service.save_manual_html_edit(figure_id, payload)
        except KeyError as exc:
            raise ApiFailure(404, "figure_not_found", "Figure not found") from exc
        except ValueError as exc:
            raise ApiFailure(422, "invalid_figure_html", str(exc)) from exc

    @app.get("/figures/{figure_id}/versions", response_model=list[VersionSummary])
    def list_versions(figure_id: str) -> list[dict]:
        _required(database.get_figure(figure_id), "figure_not_found", "Figure not found")
        return database.list_versions(figure_id)

    @app.get("/figures/{figure_id}/versions/{version}", response_model=VersionView)
    def get_version(figure_id: str, version: int) -> dict:
        return _required(
            database.get_version(figure_id, version),
            "version_not_found", "Figure version not found",
        )

    @app.post("/figures/{figure_id}/versions/{version}/restore", response_model=VersionView)
    def restore_version(figure_id: str, version: int) -> dict:
        try:
            return service.restore_version(figure_id, version)
        except KeyError as exc:
            raise ApiFailure(404, "version_not_found", "Figure version not found") from exc

    @app.get("/figures/{figure_id}/artifacts/{format_name}")
    def download_artifact(
        figure_id: str,
        format_name: Literal[
            "svg", "drawio", "json", "html", "paper-map", "repository-map",
            "code-context", "visual-design", "visual-prompt", "reference-search",
            "visual-sketch", "sketch-layout", "drawer-audit",
        ],
        version: int | None = None,
    ) -> FileResponse:
        figure = _required(database.get_figure(figure_id), "figure_not_found", "Figure not found")
        target_version = version or figure["current_version"]
        artifact = _required(
            database.get_artifact(figure_id, target_version, format_name),
            "artifact_not_found", "Figure artifact not found",
        )
        path = Path(artifact["path"])
        if not path.is_file():
            raise ApiFailure(410, "artifact_missing", "Artifact file is no longer available")
        suffixes = {
            "visual-sketch": "png", "visual-prompt": "txt", "html": "html",
            "svg": "svg", "drawio": "drawio", "json": "json",
        }
        suffix = suffixes.get(format_name, "json")
        return FileResponse(
            path, media_type=artifact["mime_type"],
            filename=f"{figure_id}-v{target_version}.{suffix}",
        )

    return app


def _required(value, code: str, message: str):
    if value is None:
        raise ApiFailure(404, code, message)
    return value
