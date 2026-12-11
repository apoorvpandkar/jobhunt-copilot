"""Export a reviewable draft. Only edits the user accepted are applied."""
from __future__ import annotations

from .models import Analysis

BANNER = "<!-- DRAFT FOR YOUR REVIEW. Not submitted anywhere. Verify every line is true before using. -->"


def resume_markdown(lines: list[str], a: Analysis) -> str:
    out = list(lines)
    bmap = {b.id: b for b in a.bullets}
    for e in a.edits:
        if e.decision == "accepted":
            b = bmap[e.bullet_id]
            out[b.line_no] = b.prefix + e.suggested
    return BANNER + "\n\n" + "\n".join(out) + "\n"


def review_report(a: Analysis) -> str:
    bmap = {b.id: b for b in a.bullets}
    rows = ["# Review report", "", "## Requirement checklist", ""]
    for r in a.requirements:
        m = next(m for m in a.matches if m.requirement_id == r.id)
        tag = {"strong": "✅ strong", "partial": "🟡 partial", "none": "❌ no evidence found"}[m.status]
        rows.append(f"- **{r.text}** ({r.importance}): {tag}")
        for bid in m.bullet_ids:
            rows.append(f"  - [{bid}] {bmap[bid].text}")
        rows.append(f"  - _{m.rationale}_")
    rows += ["", "## Edit decisions", ""]
    for e in a.edits:
        rows += [f"- [{e.decision}] {e.bullet_id}", f"  - was: {e.original}", f"  - now: {e.suggested}"]
    gaps = [r.text for r in a.requirements
            if next(m for m in a.matches if m.requirement_id == r.id).status == "none"]
    if gaps:
        rows += ["", "## Gaps (no evidence in your resume)", "",
                 "Add these yourself only if they are true; the copilot will not."]
        rows += [f"- {g}" for g in gaps]
    return "\n".join(rows) + "\n"
