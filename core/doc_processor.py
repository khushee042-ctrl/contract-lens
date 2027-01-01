"""Page-aware PDF & DOCX ingestion and clause-preserving chunking."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from core.docx_parser import extract_docx_sections


def ingest_document(source_path: str | Path, output_pdf_path: str | Path) -> dict[str, Any]:
    """Normalize PDF/DOCX to PDF, extract page-numbered text, and chunk cleanly."""
    src = Path(source_path)
    out_pdf = Path(output_pdf_path)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    suffix = src.suffix.lower()

    if suffix == ".pdf":
        if src.resolve() != out_pdf.resolve():
            out_pdf.write_bytes(src.read_bytes())
        pages = _extract_pdf_pages(out_pdf)
    elif suffix == ".docx":
        sections = extract_docx_sections(src)
        _render_sections_to_pdf(sections, out_pdf, title=src.stem)
        pages = _extract_pdf_pages(out_pdf)
    else:
        raise ValueError(f"Unsupported file type '{suffix}'. Please upload a .pdf or .docx contract.")

    annotated_parts = []
    chunks: list[dict[str, Any]] = []
    low_text_pages: list[int] = []

    for page_num, text in pages:
        cleaned = _clean_text(text)
        if len(cleaned) < 40:
            low_text_pages.append(page_num)
        annotated_parts.append(f"=== PAGE {page_num} ===\n{cleaned}")
        for chunk in _chunk_page_text(page_num, cleaned):
            chunks.append(chunk)

    return {
        "pdf_path": str(out_pdf),
        "page_count": len(pages),
        "low_text_pages": low_text_pages,
        "annotated_text": "\n\n".join(annotated_parts),
        "chunks": chunks,
    }


def _extract_pdf_pages(pdf_path: Path) -> list[tuple[int, str]]:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    pages: list[tuple[int, str]] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = page.extract_text() or ""
        pages.append((idx, txt))
    return pages


def _render_sections_to_pdf(sections: list[dict[str, str]], out_pdf: Path, title: str) -> None:
    from core.pdf_writer import write_text_pdf

    # Group sections across pages (~2200 chars per page) so long DOCX files stay clean
    pages: list[tuple[str, list[tuple[str, str]]]] = []
    current_sections: list[tuple[str, str]] = []
    char_budget = 0
    for block in sections:
        sec = block.get("section", "")
        txt = block.get("text", "")
        if current_sections and char_budget + len(txt) > 2200:
            pages.append((title if not pages else f"{title} (cont.)", current_sections))
            current_sections = []
            char_budget = 0
        current_sections.append((sec if sec != "General" else "", txt))
        char_budget += len(sec) + len(txt)
    if current_sections or not pages:
        pages.append((title if not pages else f"{title} (cont.)", current_sections))

    write_text_pdf(out_pdf, pages)


def _chunk_page_text(page_num: int, text: str, max_chars: int = 950) -> list[dict[str, Any]]:
    if not text.strip():
        return []
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    if len(paragraphs) <= 1:
        paragraphs = [line.strip() for line in text.splitlines() if line.strip()]

    chunks: list[dict[str, Any]] = []
    current_section = f"Page {page_num}"
    buffer: list[str] = []
    buffer_len = 0

    for para in paragraphs:
        if _looks_like_heading(para):
            current_section = para[:100]
        if buffer and buffer_len + len(para) > max_chars:
            chunks.append(
                {
                    "id": f"chk_{uuid.uuid4().hex[:12]}",
                    "page_number": page_num,
                    "section_title": current_section,
                    "content": "\n".join(buffer),
                }
            )
            # Keep last paragraph as light overlap for boundary continuity
            overlap = buffer[-1] if len(buffer[-1]) < 240 else ""
            buffer = [overlap] if overlap else []
            buffer_len = len(overlap)
        buffer.append(para)
        buffer_len += len(para) + 1

    if buffer:
        chunks.append(
            {
                "id": f"chk_{uuid.uuid4().hex[:12]}",
                "page_number": page_num,
                "section_title": current_section,
                "content": "\n".join(buffer),
            }
        )
    return chunks


def _looks_like_heading(text: str) -> bool:
    if len(text) > 85:
        return False
    stripped = text.strip()
    if stripped.isupper() and len(stripped) > 4:
        return True
    first = stripped.split(" ", 1)[0].rstrip(".)")
    return first.replace(".", "").isdigit()


def _clean_text(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _latin1_safe(text: str) -> str:
    replacements = {
        "\u2014": "--",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "*",
        "\u00a0": " ",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", errors="replace").decode("latin-1")
