"""Document parsing (Docling) and deterministic bullet segmentation."""
from __future__ import annotations

import re
from pathlib import Path

from .models import Bullet

_LIST = re.compile(r"^(\s*(?:[-*•·▪◦]|\d+[.)])\s+)(.*\S)\s*$")
_HEADING = re.compile(r"^\s*#{1,6}\s*(.+?)\s*$")


def to_markdown(path: str | Path) -> str:
    """PDF/DOCX/etc. go through Docling; plain text and markdown are read directly."""
    p = Path(path)
    if p.suffix.lower() in {".txt", ".md", ".markdown"}:
        return p.read_text(encoding="utf-8")
    from docling.document_converter import DocumentConverter  # heavy import, keep lazy

    return DocumentConverter().convert(str(p)).document.export_to_markdown()


def segment(markdown: str) -> tuple[list[str], list[Bullet]]:
    """Split a resume into citable bullets. Returns (lines, bullets).

    IDs are assigned here, in code, so the LLM can only ever cite bullets that exist.
    """
    lines = markdown.splitlines()
    bullets: list[Bullet] = []
    section = "Header"
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        if m := _HEADING.match(line):
            section = m.group(1)
            continue
        if m := _LIST.match(line):
            prefix, text = m.group(1), m.group(2)
        elif len(line.strip()) >= 40:  # prose line (summary, role description)
            prefix, text = "", line.strip()
        else:
            continue  # contact info, dates, short titles
        bullets.append(Bullet(id=f"b{len(bullets) + 1}", section=section, line_no=i, prefix=prefix, text=text))
    return lines, bullets
