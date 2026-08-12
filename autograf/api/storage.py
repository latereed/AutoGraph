"""Workspace storage and defensive ZIP extraction."""

from __future__ import annotations

import shutil
import stat
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

IGNORED_PARTS = {".git", ".hg", ".venv", "venv", "node_modules", "__pycache__"}


class ArchiveError(ValueError):
    pass


def extract_repository_zip(
    archive: Path,
    destination: Path,
    *,
    max_files: int = 5000,
    max_uncompressed_bytes: int = 200 * 1024 * 1024,
) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    try:
        with ZipFile(archive) as bundle:
            files = [item for item in bundle.infolist() if not item.is_dir()]
            if len(files) > max_files:
                raise ArchiveError(f"archive exceeds {max_files} files")
            total_size = sum(item.file_size for item in files)
            if total_size > max_uncompressed_bytes:
                raise ArchiveError("archive exceeds uncompressed size limit")
            extracted = 0
            for item in files:
                relative = _safe_relative_path(item.filename)
                if any(part in IGNORED_PARTS for part in relative.parts):
                    continue
                mode = (item.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    raise ArchiveError("symbolic links are not allowed in repository archives")
                target = (root / Path(*relative.parts)).resolve()
                if root not in target.parents:
                    raise ArchiveError(f"archive path escapes destination: {item.filename}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(item) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
                extracted += 1
            if extracted == 0:
                raise ArchiveError("archive contains no usable files")
    except BadZipFile as exc:
        raise ArchiveError("invalid ZIP archive") from exc
    return _collapse_single_directory(root)


def _safe_relative_path(value: str) -> PurePosixPath:
    normalized = value.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise ArchiveError(f"unsafe archive path: {value}")
    if ":" in path.parts[0]:
        raise ArchiveError(f"unsafe archive drive path: {value}")
    return path


def _collapse_single_directory(root: Path) -> Path:
    entries = list(root.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return root
