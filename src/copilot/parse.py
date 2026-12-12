"""Document parsing (Docling) and deterministic bullet segmentation."""
from __future__ import annotations

import html
import re
from pathlib import Path

from .models import Bullet

_LIST = re.compile(r"^(\s*(?:[-*•·▪◦]|\d+[.)])\s+)(.*\S)\s*$")
_HEADING = re.compile(r"^\s*#{1,6}\s*(.+?)\s*$")
_BOLD_TITLE = re.compile(r"^\s*\*\*")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_TABLE_SEP = re.compile(r"^\s*\|[\s:|-]+\|\s*$")


def clean(s: str) -> str:
    """Strip markdown emphasis/links and HTML entities, collapse whitespace."""
    s = _LINK.sub(r"\1", s).replace("**", "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def _is_real_heading(text: str) -> bool:
    """Docling renders DOCX list items as '## text'. A real heading is short and not a sentence."""
    return len(text) < 40 and len(text.split()) <= 8 and not text.rstrip().endswith((".", ";"))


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
    `lines` is normalised so list items Docling emitted as '## ...' become '- ...'.
    Entry titles (bold job/degree/project lines) and table rows are citable as evidence
    but marked editable=False: rewriting them would break the document's formatting.
    """
    lines = markdown.splitlines()
    bullets: list[Bullet] = []
    section = "Header"

    def add(i: int, prefix: str, text: str, editable: bool = True) -> None:
        bullets.append(Bullet(id=f"b{len(bullets) + 1}", section=section, line_no=i, prefix=prefix,
                              text=text, editable=editable))

    for i, line in enumerate(lines):
        if not line.strip() or _TABLE_SEP.match(line) or _EMAIL.search(line):
            continue
        if line.lstrip().startswith("|"):  # table row, e.g. a skills grid
            cells = [clean(c) for c in line.strip().strip("|").split("|")]
            add(i, "", ": ".join(c for c in cells if c), editable=False)
        elif m := _HEADING.match(line):
            text = clean(m.group(1))
            if _is_real_heading(text):
                section = text
            else:  # a list item in disguise
                lines[i] = "- " + text
                add(i, "- ", text)
        elif _BOLD_TITLE.match(line):
            title = clean(line)
            section = title
            if not (title.isupper() and "|" not in title):  # ALL-CAPS titles are just section names
                add(i, "", title, editable=False)
        elif m := _LIST.match(line):
            add(i, m.group(1), clean(m.group(2)))
        elif len(line.strip()) >= 40:  # prose line (summary, role description)
            add(i, "", clean(line))
    return lines, bullets
