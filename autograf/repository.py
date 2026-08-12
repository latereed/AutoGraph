"""Static Python repository evidence extraction."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

IGNORED_DIRECTORIES = {".git", ".hg", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", ".venv", "venv", "node_modules"}


class RepositoryModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ImportRecord(RepositoryModel):
    module: str
    name: str | None = None
    alias: str | None = None
    line: int = Field(ge=1)


class CallRecord(RepositoryModel):
    caller: str
    callee: str
    line: int = Field(ge=1)
    column: int = Field(ge=0)
    assigned_to: str | None = None


class SymbolRecord(RepositoryModel):
    qualified_name: str
    kind: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    bases: list[str] = Field(default_factory=list)
    decorators: list[str] = Field(default_factory=list)
    parameters: list[str] = Field(default_factory=list)
    semantic_tags: list[str] = Field(default_factory=list)
    docstring: str | None = None


class ModuleRecord(RepositoryModel):
    path: str
    module: str
    imports: list[ImportRecord] = Field(default_factory=list)
    symbols: list[SymbolRecord] = Field(default_factory=list)
    calls: list[CallRecord] = Field(default_factory=list)
    is_entrypoint: bool = False


class ConfigFileRecord(RepositoryModel):
    path: str
    format: str
    keys: list[str] = Field(default_factory=list)


class ScanError(RepositoryModel):
    path: str
    message: str


class RepositoryIndex(RepositoryModel):
    root: str
    modules: list[ModuleRecord]
    config_files: list[ConfigFileRecord] = Field(default_factory=list)
    errors: list[ScanError] = Field(default_factory=list)


def scan_repository(root: str | Path) -> RepositoryIndex:
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise ValueError(f"repository root is not a directory: {root_path}")
    modules: list[ModuleRecord] = []
    errors: list[ScanError] = []
    for path in sorted(root_path.rglob("*.py")):
        relative = path.relative_to(root_path)
        if any(part in IGNORED_DIRECTORIES for part in relative.parts):
            continue
        try:
            source = path.read_text(encoding="utf-8-sig")
            tree = ast.parse(source, filename=str(relative))
        except (OSError, UnicodeError, SyntaxError) as exc:
            errors.append(ScanError(path=relative.as_posix(), message=str(exc)))
            continue
        modules.append(_scan_module(tree, relative))
    return RepositoryIndex(
        root=str(root_path), modules=modules,
        config_files=_scan_config_files(root_path), errors=errors,
    )


def _scan_module(tree: ast.Module, relative: Path) -> ModuleRecord:
    module_name = ".".join(relative.with_suffix("").parts)
    visitor = _ModuleVisitor(module_name)
    visitor.visit(tree)
    _apply_semantic_tags(visitor.symbols, visitor.imports)
    return ModuleRecord(
        path=relative.as_posix(), module=module_name, imports=visitor.imports,
        symbols=visitor.symbols, calls=visitor.calls,
        is_entrypoint=visitor.has_main_guard or relative.name in {"train.py", "main.py", "run.py"},
    )


class _ModuleVisitor(ast.NodeVisitor):
    def __init__(self, module_name: str) -> None:
        self.module_name = module_name
        self.scope: list[str] = []
        self.imports: list[ImportRecord] = []
        self.symbols: list[SymbolRecord] = []
        self.calls: list[CallRecord] = []
        self.assignment_target: str | None = None
        self.call_depth = 0
        self.has_main_guard = False

    def visit_Import(self, node: ast.Import) -> None:
        for item in node.names:
            self.imports.append(ImportRecord(module=item.name, alias=item.asname, line=node.lineno))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = "." * node.level + (node.module or "")
        for item in node.names:
            self.imports.append(ImportRecord(module=module, name=item.name, alias=item.asname, line=node.lineno))

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._record_symbol(node, "class", [_expression_name(base) for base in node.bases])
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node, "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function")

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node, "async_function")

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, kind: str) -> None:
        self._record_symbol(node, "method" if self.scope else kind)
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_Call(self, node: ast.Call) -> None:
        callee = _expression_name(node.func)
        if callee:
            caller = ".".join([self.module_name, *self.scope])
            self.calls.append(CallRecord(
                caller=caller, callee=callee, line=node.lineno, column=node.col_offset,
                assigned_to=self.assignment_target if self.call_depth == 0 else None,
            ))
        self.call_depth += 1
        self.generic_visit(node)
        self.call_depth -= 1

    def visit_Assign(self, node: ast.Assign) -> None:
        previous = self.assignment_target
        self.assignment_target = _expression_name(node.targets[0]) if node.targets else None
        self.visit(node.value)
        self.assignment_target = previous

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is None:
            return
        previous = self.assignment_target
        self.assignment_target = _expression_name(node.target)
        self.visit(node.value)
        self.assignment_target = previous

    def visit_If(self, node: ast.If) -> None:
        if _is_main_guard(node.test):
            self.has_main_guard = True
        self.generic_visit(node)

    def _record_symbol(self, node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef,
                       kind: str, bases: list[str] | None = None) -> None:
        qualified = ".".join([self.module_name, *self.scope, node.name])
        self.symbols.append(SymbolRecord(
            qualified_name=qualified, kind=kind, line_start=node.lineno,
            line_end=getattr(node, "end_lineno", node.lineno),
            bases=[base for base in bases or [] if base],
            decorators=[name for item in node.decorator_list if (name := _expression_name(item))],
            parameters=_parameters(node) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else [],
            docstring=ast.get_docstring(node, clean=True),
        ))


def _expression_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _expression_name(node.value)
        return f"{prefix}.{node.attr}" if prefix else node.attr
    if isinstance(node, ast.Subscript):
        return _expression_name(node.value)
    return ""


def _parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    arguments = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
    return [argument.arg for argument in arguments]


def _is_main_guard(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Compare)
        and isinstance(node.left, ast.Name)
        and node.left.id == "__name__"
        and len(node.ops) == 1
        and isinstance(node.ops[0], ast.Eq)
        and len(node.comparators) == 1
        and isinstance(node.comparators[0], ast.Constant)
        and node.comparators[0].value == "__main__"
    )


def _apply_semantic_tags(symbols: list[SymbolRecord], imports: list[ImportRecord]) -> None:
    aliases: dict[str, str] = {}
    for item in imports:
        key = item.alias or item.name or item.module.split(".")[-1]
        aliases[key] = f"{item.module}.{item.name}" if item.name else item.module
    for symbol in symbols:
        name = symbol.qualified_name.rsplit(".", 1)[-1].lower()
        resolved_bases = []
        for base in symbol.bases:
            parts = base.split(".")
            resolved_bases.append(".".join([aliases.get(parts[0], parts[0]), *parts[1:]]))
        bases = " ".join(resolved_bases).lower()
        tags: list[str] = []
        if symbol.kind == "class" and ("module" in bases or name.endswith(("model", "encoder", "decoder", "network"))):
            tags.append("model")
        if symbol.kind == "class" and ("dataset" in bases or name.endswith("dataset")):
            tags.append("dataset")
        if name in {"train", "train_epoch", "fit", "training_step"}:
            tags.append("training")
        if name in {"evaluate", "evaluation", "test", "validate", "infer", "inference", "predict"}:
            tags.append("evaluation")
        if name == "forward":
            tags.append("forward")
        if name == "main":
            tags.append("entrypoint")
        symbol.semantic_tags = tags


def _scan_config_files(root: Path) -> list[ConfigFileRecord]:
    records: list[ConfigFileRecord] = []
    for extension in ("*.json", "*.yaml", "*.yml"):
        for path in sorted(root.rglob(extension)):
            relative = path.relative_to(root)
            if any(part in IGNORED_DIRECTORIES for part in relative.parts):
                continue
            try:
                text = path.read_text(encoding="utf-8-sig")
                if path.suffix == ".json":
                    value = json.loads(text)
                    keys = sorted(value) if isinstance(value, dict) else []
                    kind = "json"
                else:
                    keys = sorted({line.split(":", 1)[0].strip() for line in text.splitlines()
                                   if line and not line[0].isspace() and ":" in line and not line.lstrip().startswith("#")})
                    kind = "yaml"
                records.append(ConfigFileRecord(path=relative.as_posix(), format=kind, keys=keys))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
    return records
