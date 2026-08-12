"""PDF paper extraction with page- and section-level provenance."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from autograf.schema import EvidenceRef, EvidenceType


class PaperModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PaperPage(PaperModel):
    number: int = Field(ge=1)
    text: str


class PaperSection(PaperModel):
    title: str
    page_start: int = Field(ge=1)
    page_end: int = Field(ge=1)
    text: str


class PaperClaim(PaperModel):
    id: str
    page: int = Field(ge=1)
    section: str
    text: str
    keywords: list[str]


class PaperDocument(PaperModel):
    schema_version: str = "1.0"
    source_path: str
    title: str
    page_count: int
    pages: list[PaperPage]
    sections: list[PaperSection]
    method_claims: list[PaperClaim]


_HEADING = re.compile(
    r"^(?:(?:\d+(?:\.\d+)*)\s+)?(abstract|introduction|background|related work|"
    r"method(?:s|ology)?|approach|model|architecture|implementation|experiments?|"
    r"results?|discussion|conclusion|references)\s*$",
    re.IGNORECASE,
)
_METHOD_SECTIONS = {"method", "methods", "methodology", "approach", "model", "architecture", "implementation"}
_METHOD_TERMS = {
    "input", "dataset", "data", "preprocess", "encoder", "decoder", "network", "model",
    "train", "training", "loss", "optimizer", "inference", "predict", "evaluation", "output",
}


def extract_paper(path: str | Path, max_pages: int = 100) -> PaperDocument:
    source = Path(path).resolve()
    title, raw_pages = _read_pdf(source, max_pages)
    pages = [PaperPage(number=index + 1, text=_normalize_text(text))
             for index, text in enumerate(raw_pages)]
    sections = _extract_sections(pages)
    claims = _extract_method_claims(sections)
    return PaperDocument(
        source_path=str(source), title=title or source.stem,
        page_count=len(pages), pages=pages, sections=sections, method_claims=claims,
    )


def _read_pdf(path: Path, max_pages: int) -> tuple[str, list[str]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF support requires pypdf; install AutoGraph with PDF dependencies") from exc
    reader = PdfReader(path)
    if reader.is_encrypted:
        raise ValueError("encrypted PDFs are not supported")
    if len(reader.pages) > max_pages:
        raise ValueError(f"PDF exceeds the {max_pages}-page limit")
    title = str(reader.metadata.title or "").strip() if reader.metadata else ""
    return title, [(page.extract_text() or "") for page in reader.pages]


def _normalize_text(value: str) -> str:
    value = value.replace("\x00", " ").replace("\r", "\n")
    value = re.sub(r"(?<=\w)-\n(?=\w)", "", value)
    lines = [re.sub(r"\s+", " ", line).strip() for line in value.splitlines()]
    return "\n".join(line for line in lines if line)


def _extract_sections(pages: list[PaperPage]) -> list[PaperSection]:
    chunks: list[tuple[str, int, list[str]]] = []
    current_title, current_page, current_lines = "Document", 1, []
    for page in pages:
        for line in page.text.splitlines():
            match = _HEADING.fullmatch(line.strip().rstrip(":"))
            if match:
                if current_lines:
                    chunks.append((current_title, current_page, current_lines))
                current_title, current_page, current_lines = match.group(1).title(), page.number, []
            else:
                current_lines.append(line)
    if current_lines or not chunks:
        chunks.append((current_title, current_page, current_lines))
    return [PaperSection(
        title=title, page_start=start,
        page_end=(chunks[index + 1][1] if index + 1 < len(chunks) else len(pages)),
        text=" ".join(lines).strip(),
    ) for index, (title, start, lines) in enumerate(chunks)]


def _extract_method_claims(sections: list[PaperSection]) -> list[PaperClaim]:
    claims: list[PaperClaim] = []
    for section in sections:
        section_is_method = section.title.lower() in _METHOD_SECTIONS
        sentences = re.split(r"(?<=[.!?])\s+", section.text)
        for sentence in sentences:
            sentence = sentence.strip()
            tokens = sorted(_tokens(sentence) & _METHOD_TERMS)
            if len(sentence) < 25 or (not section_is_method and len(tokens) < 2):
                continue
            claims.append(PaperClaim(
                id=f"paper-claim-{len(claims) + 1}", page=section.page_start,
                section=section.title, text=sentence[:1200], keywords=tokens,
            ))
    return claims


def paper_tokens(value: str) -> set[str]:
    return _tokens(value)


def build_paper_evidence(paper: PaperDocument) -> list[EvidenceRef]:
    """Expose every extracted method claim as stable, model-citable evidence."""
    return [EvidenceRef(
        id=f"paper-{claim.id}", type=EvidenceType.PAPER, source=paper.title,
        path=paper.source_path, page=claim.page, section=claim.section,
        quote=claim.text, confidence=0.8,
    ) for claim in paper.method_claims]


def _tokens(value: str) -> set[str]:
    value = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", value)
    tokens = set(re.findall(r"[a-z][a-z0-9]+", value.lower()))
    expanded = set(tokens)
    for token in tokens:
        if token.endswith("ing") and len(token) > 5:
            expanded.add(token[:-3])
        if token.endswith("s") and len(token) > 4:
            expanded.add(token[:-1])
    return expanded
