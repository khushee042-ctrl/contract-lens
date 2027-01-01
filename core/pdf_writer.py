"""Zero-dependency pure-Python multi-page PDF 1.4 writer for DOCX conversion & samples."""

from __future__ import annotations

import textwrap
from pathlib import Path


def write_text_pdf(
    output_path: str | Path,
    pages: list[tuple[str, list[tuple[str, str]]]],
) -> Path:
    """Write structured (header, [(heading, body), ...]) pages into a valid multi-page PDF."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    # PDF objects (1-indexed):
    # 1: Catalog, 2: Pages, 3: Helvetica Regular, 4: Helvetica Bold, then pairs of (Page, Stream)
    objects: list[bytes] = []
    page_ids: list[int] = []

    next_id = 5
    page_objs: list[tuple[int, bytes, int, bytes]] = []
    total_pages = len(pages)

    for idx, (header, sections) in enumerate(pages, start=1):
        stream_bytes = _build_page_stream(header, sections, idx, total_pages)
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_ids.append(page_id)

        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("latin-1")
        content_dict = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream"
        )
        page_objs.append((page_id, page_dict, content_id, content_dict))

    kids_str = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids_str}] /Count {len(page_ids)} >>".encode("latin-1"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

    for _, p_bytes, _, c_bytes in page_objs:
        objects.append(p_bytes)
        objects.append(c_bytes)

    pdf_chunks = [b"%PDF-1.4\n"]
    offsets = [0]
    for obj_id, obj_bytes in enumerate(objects, start=1):
        offsets.append(sum(len(c) for c in pdf_chunks))
        pdf_chunks.append(f"{obj_id} 0 obj\n".encode("latin-1"))
        pdf_chunks.append(obj_bytes)
        pdf_chunks.append(b"\nendobj\n")

    xref_offset = sum(len(c) for c in pdf_chunks)
    pdf_chunks.append(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    pdf_chunks.append(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf_chunks.append(f"{off:010d} 00000 n \n".encode("latin-1"))

    pdf_chunks.append(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("latin-1")
    )
    out.write_bytes(b"".join(pdf_chunks))
    return out


def _build_page_stream(
    header: str,
    sections: list[tuple[str, str]],
    page_num: int,
    total_pages: int,
) -> bytes:
    cmds: list[str] = ["BT"]
    y = 748

    # Document page header
    for line in textwrap.wrap(_safe_text(header), width=66) or [""]:
        cmds.append(f"/F2 13 Tf 1 0 0 1 54 {y} Tm ({_pdf_escape(line)}) Tj")
        y -= 18
    y -= 10

    for heading, body in sections:
        if heading:
            for hline in textwrap.wrap(_safe_text(heading), width=74):
                if y < 65:
                    break
                cmds.append(f"/F2 10.5 Tf 1 0 0 1 54 {y} Tm ({_pdf_escape(hline)}) Tj")
                y -= 15
        for para in body.splitlines():
            wrapped = textwrap.wrap(_safe_text(para), width=84) or [""]
            for bline in wrapped:
                if y < 58:
                    break
                cmds.append(f"/F1 10 Tf 1 0 0 1 54 {y} Tm ({_pdf_escape(bline)}) Tj")
                y -= 14
        y -= 10

    cmds.append(
        f"/F1 8.5 Tf 1 0 0 1 500 32 Tm ({_pdf_escape(f'Page {page_num} of {total_pages}')}) Tj"
    )
    cmds.append("ET")
    return "\n".join(cmds).encode("latin-1")


def _safe_text(text: str) -> str:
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


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
