import json

from pydantic_ai.messages import ModelResponse, TextPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from copilot import db, export, guard
from copilot.parse import segment
from copilot.pipeline import analyze

RESUME = """# Jane Doe
jane@example.com

## Experience
### Acme Corp, Data Engineer
- Built ETL pipelines in Python and Airflow that load 2M rows daily
- Mentored two junior analysts on SQL best practices
- Maintained internal dashboards for the finance team
"""

JD = """We are hiring a Data Engineer.
Requirements: Experience building data pipelines in Python. Experience with Kubernetes.
Nice to have: Mentoring junior engineers."""


# ---- guard -------------------------------------------------------------------
def test_guard_blocks_new_numbers_and_terms():
    orig = "Built ETL pipelines in Python and Airflow that load 2M rows daily"
    assert guard.check_edit(orig, "Built Python and Airflow ETL pipelines loading 2M rows daily", []).ok
    assert not guard.check_edit(orig, "Built ETL pipelines that cut costs by 40%", []).ok
    assert not guard.check_edit(orig, "Built ETL pipelines in Python on Kubernetes", []).ok
    assert not guard.check_edit(orig, "Built ETL pipelines for hundreds of clients", []).ok


def test_guard_soft_flags_jd_borrowing():
    v = guard.check_edit("Maintained dashboards", "Maintained scalable dashboards", ["scalable dashboards"])
    assert v.ok and v.soft


def test_segment_ids_and_lines():
    lines, bullets = segment(RESUME)
    assert [b.id for b in bullets] == ["b1", "b2", "b3"]
    assert lines[bullets[0].line_no].startswith("- Built")
    assert bullets[0].prefix == "- "


# ---- pipeline with a scripted fake model ------------------------------------------
def fake_model(calls):
    def fn(messages, info):
        prompt = next(p.content for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        if prompt.startswith("JOB DESCRIPTION"):
            out = {"requirements": [
                {"text": "Build data pipelines in Python", "importance": "must",
                 "jd_quote": "Experience building data pipelines in Python"},
                {"text": "Kubernetes experience", "importance": "must", "jd_quote": "Experience with Kubernetes"},
                {"text": "Mentor junior engineers", "importance": "nice", "jd_quote": "Mentoring junior engineers"},
            ]}
        elif prompt.startswith("REQUIREMENTS:"):
            out = {"matches": [
                {"requirement_id": "r1", "status": "strong", "bullet_ids": ["b1"], "rationale": "ETL in Python"},
                {"requirement_id": "r2", "status": "none", "bullet_ids": [], "rationale": "No Kubernetes."},
                {"requirement_id": "r3", "status": "partial", "bullet_ids": ["b2"], "rationale": "Mentored analysts"},
            ]}
        else:
            calls.append(prompt)
            if "ETL pipelines" in prompt and len(calls) == 1:  # first attempt fabricates a metric
                out = {"suggested": "Built Python ETL pipelines that cut runtime by 40%", "rationale": "x"}
            elif "ETL pipelines" in prompt:
                out = {"suggested": "Built Python and Airflow data pipelines loading 2M rows daily", "rationale": "y"}
            else:
                out = {"suggested": None, "rationale": "fine"}
        return ModelResponse(parts=[TextPart(json.dumps(out))])
    return FunctionModel(fn)


def test_pipeline_end_to_end_and_export(tmp_path):
    calls = []
    lines, a = analyze(RESUME, JD, fake_model(calls))

    assert [m.status for m in a.matches] == ["strong", "none", "partial"]
    assert len(calls) >= 3  # the fabricated attempt was rejected and retried
    assert len(a.edits) == 1
    assert "40%" not in a.edits[0].suggested

    con = db.connect(":memory:")
    did = db.save_draft(con, "t", lines, JD, a)
    _, lines2, _, a2 = db.load_draft(con, did)
    e = a2.edits[0]
    assert "- Built ETL" in export.resume_markdown(lines2, a2)  # pending => unchanged
    db.set_decision(con, e.id, "accepted")
    _, lines3, _, a3 = db.load_draft(con, did)
    md = export.resume_markdown(lines3, a3)
    assert "- Built Python and Airflow data pipelines loading 2M rows daily" in md and "DRAFT" in md
    assert "no evidence found" in export.review_report(a3)


# ---- parsing: Docling-style output (DOCX lists arrive as '## ...') -----------------
DOCLING = """**JANE DOE**

**Data Analyst | Business Intelligence &amp; Reporting**

**jane@example.com | 555-010-0000 | Dallas, TX |** [**LinkedIn**](https://linkedin.com/in/jane)

**SUMMARY**

Data analyst with 7 years in BI and financial reporting across healthcare and lending.

**PROFESSIONAL EXPERIENCE**

**Acme Corp, TX | Data Analyst \t\t  DEC 2022 - PRESENT**

## Wrote complex SQL Server queries on patient and operational data for leadership.

## Automated recurring reports with Python, reducing generation time by 50%.

**Globex, USA |Data Analyst \t AUG 2021 – NOV 2022**

## Queried the Snowflake data warehouse to find high-value customer segments.

## Short heading-like text

**EDUCATION**

**Master’s in Computer Science | State University, USA\t MAY 2021**

**AREAS OF EXPERTISE**

| **Languages &amp; Data**   | SQL, Python, R   |
|-----------------------------|------------------|
| **BI &amp; Visualization**  | Power BI, Tableau |
"""


def test_segment_docling_list_items_are_bullets_not_headings():
    lines, bullets = segment(DOCLING)
    texts = [b.text for b in bullets]
    for t in ("Wrote complex SQL Server queries on patient and operational data for leadership.",
              "Automated recurring reports with Python, reducing generation time by 50%.",
              "Queried the Snowflake data warehouse to find high-value customer segments."):
        b = bullets[texts.index(t)]
        assert b.editable and b.prefix == "- "
        assert lines[b.line_no] == "- " + t  # normalised so export is clean markdown
    # a short '##' line is still a real heading, not a bullet
    assert "Short heading-like text" not in texts


def test_segment_sections_follow_job_headers():
    _, bullets = segment(DOCLING)
    by = {b.text: b for b in bullets}
    assert by["Wrote complex SQL Server queries on patient and operational data for leadership."].section \
        == "Acme Corp, TX | Data Analyst DEC 2022 - PRESENT"
    assert by["Queried the Snowflake data warehouse to find high-value customer segments."].section \
        .startswith("Globex")


def test_segment_titles_and_tables_are_citable_but_not_editable():
    _, bullets = segment(DOCLING)
    by = {b.text: b for b in bullets}
    degree = by["Master’s in Computer Science | State University, USA MAY 2021"]
    assert not degree.editable
    skills = by["Languages & Data: SQL, Python, R"]  # entity unescaped, markup stripped
    assert not skills.editable
    # contact line, ALL-CAPS section names and the table separator are never bullets
    assert not any("jane@example.com" in t or t in {"SUMMARY", "EDUCATION", "JANE DOE"} or "---" in t
                   for t in by)
    assert not any("&amp;" in t or "**" in t for t in by)
    assert sum(not b.editable for b in bullets) >= 4


def test_pipeline_never_edits_non_editable_bullets():
    calls = []

    def fn(messages, info):
        prompt = next(p.content for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        if prompt.startswith("JOB DESCRIPTION"):
            out = {"requirements": [{"text": "Python", "importance": "must", "jd_quote": "Python"}]}
        elif prompt.startswith("REQUIREMENTS:"):
            ids = [ln.split("]")[0][1:] for ln in prompt.splitlines()
                   if ln.startswith("[b") and ("Python, R" in ln or "Automated recurring" in ln)]
            out = {"matches": [{"requirement_id": "r1", "status": "strong", "bullet_ids": ids, "rationale": "x"}]}
        else:
            calls.append(prompt)
            out = {"suggested": None, "rationale": "fine"}
        return ModelResponse(parts=[TextPart(json.dumps(out))])

    _, a = analyze(DOCLING, "We need Python.", FunctionModel(fn))
    cited = a.matches[0].bullet_ids
    assert len(cited) == 2 and any(not {b.id: b for b in a.bullets}[i].editable for i in cited)
    assert len(calls) == 1  # only the editable bullet reached the edit step
