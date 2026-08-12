"""Conversion from repository facts to stable Figure IR evidence records."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from autograf.repository import CallRecord, ModuleRecord, RepositoryIndex, SymbolRecord
from autograf.schema import EvidenceRef, EvidenceType


@dataclass(frozen=True)
class EvidenceCatalog:
    records: list[EvidenceRef]
    symbols: dict[tuple[str, str], str]
    calls: dict[tuple[str, int, int, str], str]

    def for_symbol(self, module: ModuleRecord, symbol: SymbolRecord) -> str:
        return self.symbols[(module.path, symbol.qualified_name)]

    def for_call(self, module: ModuleRecord, call: CallRecord) -> str:
        return self.calls[(module.path, call.line, call.column, call.callee)]


def build_code_evidence(index: RepositoryIndex) -> EvidenceCatalog:
    records: list[EvidenceRef] = []
    symbols: dict[tuple[str, str], str] = {}
    calls: dict[tuple[str, int, int, str], str] = {}
    source = Path(index.root).name
    for module in index.modules:
        for symbol in module.symbols:
            evidence_id = _stable_id("symbol", module.path, symbol.qualified_name, symbol.line_start)
            symbols[(module.path, symbol.qualified_name)] = evidence_id
            records.append(EvidenceRef(
                id=evidence_id, type=EvidenceType.CODE, source=source,
                path=module.path, symbol=symbol.qualified_name,
                line_start=symbol.line_start, line_end=symbol.line_end,
                quote=f"{symbol.kind} {symbol.qualified_name.rsplit('.', 1)[-1]}",
            ))
        for call in module.calls:
            evidence_id = _stable_id("call", module.path, f"{call.column}:{call.callee}", call.line)
            calls[(module.path, call.line, call.column, call.callee)] = evidence_id
            assignment = f" assigned to {call.assigned_to}" if call.assigned_to else ""
            records.append(EvidenceRef(
                id=evidence_id, type=EvidenceType.CODE, source=source,
                path=module.path, symbol=call.caller,
                line_start=call.line, line_end=call.line,
                quote=f"calls {call.callee}{assignment}",
            ))
    return EvidenceCatalog(records=records, symbols=symbols, calls=calls)


def _stable_id(kind: str, path: str, anchor: str, line: int) -> str:
    digest = hashlib.sha1(f"{kind}:{path}:{anchor}:{line}".encode()).hexdigest()[:12]
    return f"code-{digest}"
