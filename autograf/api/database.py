"""SQLite persistence for projects, jobs, figures, and immutable versions."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from autograf.schema import FigureDocument
from autograf.validation import ValidationReport


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    repository_path TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    project_id TEXT,
                    figure_id TEXT,
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    error TEXT,
                    result_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id)
                );
                CREATE TABLE IF NOT EXISTS figures (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    current_version INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(project_id) REFERENCES projects(id)
                );
                CREATE TABLE IF NOT EXISTS figure_versions (
                    figure_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    ir_json TEXT NOT NULL,
                    source TEXT NOT NULL,
                    instruction TEXT,
                    validation_json TEXT NOT NULL,
                    provider_audit_json TEXT,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(figure_id, version),
                    FOREIGN KEY(figure_id) REFERENCES figures(id)
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    figure_id TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    format TEXT NOT NULL,
                    path TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    PRIMARY KEY(figure_id, version, format),
                    FOREIGN KEY(figure_id, version)
                        REFERENCES figure_versions(figure_id, version)
                );
                CREATE INDEX IF NOT EXISTS jobs_project_idx ON jobs(project_id);
                CREATE INDEX IF NOT EXISTS figures_project_idx ON figures(project_id);
            """)
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(projects)").fetchall()
            }
            if "paper_path" not in columns:
                connection.execute("ALTER TABLE projects ADD COLUMN paper_path TEXT")
            if "sketch_path" not in columns:
                connection.execute("ALTER TABLE projects ADD COLUMN sketch_path TEXT")
            if "reference_path" not in columns:
                connection.execute("ALTER TABLE projects ADD COLUMN reference_path TEXT")

    def create_project(self, project_id: str, name: str) -> dict[str, Any]:
        now = _now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO projects(id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (project_id, name, now, now),
            )
        return self.get_project(project_id)

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM projects WHERE id = ?", (project_id,))

    def list_projects(self) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM projects ORDER BY updated_at DESC", ())

    def set_repository_path(self, project_id: str, repository_path: str) -> dict[str, Any]:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE projects SET repository_path = ?, updated_at = ? WHERE id = ?",
                (repository_path, _now(), project_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(project_id)
        return self.get_project(project_id)

    def set_paper_path(self, project_id: str, paper_path: str) -> dict[str, Any]:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE projects SET paper_path = ?, updated_at = ? WHERE id = ?",
                (paper_path, _now(), project_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(project_id)
        return self.get_project(project_id)

    def set_sketch_path(self, project_id: str, sketch_path: str) -> dict[str, Any]:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE projects SET sketch_path = ?, updated_at = ? WHERE id = ?",
                (sketch_path, _now(), project_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(project_id)
        return self.get_project(project_id)

    def set_reference_path(self, project_id: str, reference_path: str) -> dict[str, Any]:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE projects SET reference_path = ?, updated_at = ? WHERE id = ?",
                (reference_path, _now(), project_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(project_id)
        return self.get_project(project_id)

    def create_job(self, job_id: str, kind: str, project_id: str | None,
                   figure_id: str | None = None) -> dict[str, Any]:
        now = _now()
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO jobs
                   (id, project_id, figure_id, kind, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, 'pending', ?, ?)""",
                (job_id, project_id, figure_id, kind, now, now),
            )
        return self.get_job(job_id)

    def update_job(self, job_id: str, status: str, *, error: str | None = None,
                   result: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE jobs SET status = ?, error = ?, result_json = ?, updated_at = ?
                   WHERE id = ?""",
                (status, error, json.dumps(result) if result is not None else None, _now(), job_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(job_id)
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM jobs WHERE id = ?", (job_id,))
        if row and row["result_json"]:
            row["result"] = json.loads(row.pop("result_json"))
        elif row:
            row.pop("result_json")
            row["result"] = None
        return row

    def create_figure(
        self, figure_id: str, project_id: str, document: FigureDocument,
        source: str, validation: ValidationReport, artifacts: dict[str, tuple[str, str]],
        instruction: str | None = None, provider_audit: dict | None = None,
    ) -> dict[str, Any]:
        now = _now()
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO figures
                   (id, project_id, title, current_version, created_at, updated_at)
                   VALUES (?, ?, ?, 1, ?, ?)""",
                (figure_id, project_id, document.title, now, now),
            )
            self._insert_version(
                connection, figure_id, 1, document, source, validation,
                artifacts, instruction, provider_audit,
            )
        return self.get_figure(figure_id)

    def append_version(
        self, figure_id: str, document: FigureDocument, source: str,
        validation: ValidationReport, artifacts: dict[str, tuple[str, str]],
        instruction: str | None = None, provider_audit: dict | None = None,
    ) -> dict[str, Any]:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT current_version FROM figures WHERE id = ?", (figure_id,),
            ).fetchone()
            if row is None:
                raise KeyError(figure_id)
            version = int(row["current_version"]) + 1
            self._insert_version(
                connection, figure_id, version, document, source, validation,
                artifacts, instruction, provider_audit,
            )
            connection.execute(
                "UPDATE figures SET title = ?, current_version = ?, updated_at = ? WHERE id = ?",
                (document.title, version, _now(), figure_id),
            )
        return self.get_version(figure_id, version)

    def get_figure(self, figure_id: str) -> dict[str, Any] | None:
        figure = self._one("SELECT * FROM figures WHERE id = ?", (figure_id,))
        if figure is None:
            return None
        version = self.get_version(figure_id, figure["current_version"])
        figure["document"] = version["document"]
        figure["validation"] = version["validation"]
        return figure

    def list_project_figures(self, project_id: str) -> list[dict[str, Any]]:
        return self._all(
            "SELECT * FROM figures WHERE project_id = ? ORDER BY created_at", (project_id,),
        )

    def list_versions(self, figure_id: str) -> list[dict[str, Any]]:
        return self._all(
            """SELECT figure_id, version, source, instruction, created_at
               FROM figure_versions WHERE figure_id = ? ORDER BY version""",
            (figure_id,),
        )

    def get_version(self, figure_id: str, version: int) -> dict[str, Any] | None:
        row = self._one(
            "SELECT * FROM figure_versions WHERE figure_id = ? AND version = ?",
            (figure_id, version),
        )
        if row is None:
            return None
        row["document"] = json.loads(row.pop("ir_json"))
        row["validation"] = json.loads(row.pop("validation_json"))
        provider = row.pop("provider_audit_json")
        row["provider_audit"] = json.loads(provider) if provider else None
        return row

    def get_artifact(self, figure_id: str, version: int, format_name: str) -> dict[str, Any] | None:
        return self._one(
            """SELECT * FROM artifacts
               WHERE figure_id = ? AND version = ? AND format = ?""",
            (figure_id, version, format_name),
        )

    def list_artifacts(self, figure_id: str, version: int) -> list[dict[str, Any]]:
        return self._all(
            """SELECT * FROM artifacts
               WHERE figure_id = ? AND version = ? ORDER BY format""",
            (figure_id, version),
        )

    def _insert_version(
        self, connection: sqlite3.Connection, figure_id: str, version: int,
        document: FigureDocument, source: str, validation: ValidationReport,
        artifacts: dict[str, tuple[str, str]], instruction: str | None,
        provider_audit: dict | None,
    ) -> None:
        connection.execute(
            """INSERT INTO figure_versions
               (figure_id, version, ir_json, source, instruction, validation_json,
                provider_audit_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                figure_id, version, document.model_dump_json(), source, instruction,
                validation.model_dump_json(),
                json.dumps(provider_audit) if provider_audit is not None else None, _now(),
            ),
        )
        for format_name, (path, mime_type) in artifacts.items():
            connection.execute(
                """INSERT INTO artifacts(figure_id, version, format, path, mime_type)
                   VALUES (?, ?, ?, ?, ?)""",
                (figure_id, version, format_name, path, mime_type),
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def _one(self, query: str, params: tuple) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(query, params).fetchone()
        return dict(row) if row else None

    def _all(self, query: str, params: tuple) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]
