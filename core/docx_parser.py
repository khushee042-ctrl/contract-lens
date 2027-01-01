"""Pure-Python DOCX XML text and section extractor (zero C dependencies)."""

from __future__ import annotations

import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path


WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def extract_docx_sections(docx_path: str | Path) -> list[dict[str, str]]:
    """Extract ordered paragraphs and table rows from a DOCX file using stdlib zipfile."""
    path = Path(docx_path)
    if not path.exists():
        raise FileNotFoundError(f"DOCX file not found: {path}")

    blocks: list[dict[str, str]] = []
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("Invalid DOCX archive: missing word/document.xml")
        xml_bytes = zf.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    body = root.find(f"{WORD_NS}body")
    if body is None:
        return blocks

    current_heading = "General"
    for child in body:
        tag = child.tag.replace(WORD_NS, "")
        if tag == "p":
            text = _extract_paragraph_text(child)
            if not text:
                continue
            style = _extract_paragraph_style(child)
            if "Heading" in style or _looks_like_clause_heading(text):
                current_heading = text[:120]
            blocks.append({"section": current_heading, "text": text})
        elif tag == "tbl":
            rows = []
            for tr in child.findall(f"{WORD_NS}tr"):
                cells = [
                    " ".join(
                        _extract_paragraph_text(p)
                        for p in tc.findall(f"{WORD_NS}p")
                        if _extract_paragraph_text(p)
                    )
                    for tc in tr.findall(f"{WORD_NS}tc")
                ]
                row_text = " | ".join(c for c in cells if c)
                if row_text:
                    rows.append(row_text)
            if rows:
                blocks.append({"section": current_heading, "text": "\n".join(rows)})
    return blocks


def _extract_paragraph_text(p_elem: ET.Element) -> str:
    texts = [t.text for t in p_elem.iter(f"{WORD_NS}t") if t.text]
    return "".join(texts).strip()


def _extract_paragraph_style(p_elem: ET.Element) -> str:
    p_pr = p_elem.find(f"{WORD_NS}pPr")
    if p_pr is None:
        return ""
    p_style = p_pr.find(f"{WORD_NS}pStyle")
    if p_style is None:
        return ""
    return p_style.attrib.get(f"{WORD_NS}val", "")


def _looks_like_clause_heading(text: str) -> bool:
    if len(text) > 90:
        return False
    stripped = text.strip()
    if stripped.isupper() and len(stripped) > 3:
        return True
    first = stripped.split(" ", 1)[0].rstrip(".)")
    return first.replace(".", "").isdigit()
