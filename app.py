"""Streamlit review UI.  Run:  uv run streamlit run app.py"""
import tempfile
from pathlib import Path

import streamlit as st

from copilot import db, export
from copilot.parse import to_markdown
from copilot.pipeline import DEFAULT_MODEL, analyze

st.set_page_config(page_title="Honest Job-Hunt Copilot", layout="wide")
con = db.connect()

st.title("Honest Job-Hunt Copilot")
st.caption("Maps the job's requirements to evidence already in your resume. It never invents experience, "
           "and nothing is applied or sent anywhere. You review every change.")

with st.sidebar:
    model = st.text_input("Model", DEFAULT_MODEL, help="PydanticAI model string. Needs ANTHROPIC_API_KEY for Anthropic models.")
    st.divider()
    st.subheader("Saved drafts")
    drafts = db.list_drafts(con)
    labels = {f"#{d['id']} {d['title']} ({d['created_at'][:16]})": d["id"] for d in drafts}
    pick = st.selectbox("Open a draft", ["—"] + list(labels))
    if pick != "—" and st.button("Load"):
        st.session_state["draft_id"] = labels[pick]

# ---- Input -----------------------------------------------------------------
if "draft_id" not in st.session_state:
    c1, c2 = st.columns(2)
    up = c1.file_uploader("Resume (PDF, DOCX, MD, TXT)", type=["pdf", "docx", "md", "txt"])
    jd = c2.text_area("Job description", height=300)
    title = st.text_input("Label for this draft", "Untitled role")
    if st.button("Analyze", type="primary", disabled=not (up and jd.strip())):
        with st.spinner("Parsing resume, extracting requirements, matching evidence, drafting edits…"):
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / up.name
                p.write_bytes(up.getvalue())
                md = to_markdown(p)
            try:
                lines, a = analyze(md, jd, model)
            except Exception as e:  # surface API/key problems instead of a stack trace
                st.error(f"Analysis failed: {e}")
                st.stop()
            st.session_state["draft_id"] = db.save_draft(con, title, lines, jd, a)
        st.rerun()
    st.stop()

# ---- Review ----------------------------------------------------------------
title, lines, jd_text, a = db.load_draft(con, st.session_state["draft_id"])
if st.button("← New analysis"):
    del st.session_state["draft_id"]
    st.rerun()
st.subheader(title)
bmap = {b.id: b for b in a.bullets}
tab1, tab2, tab3 = st.tabs(["Requirement checklist", "Suggested edits", "Export draft"])

with tab1:
    icon = {"strong": "✅", "partial": "🟡", "none": "❌"}
    for r in a.requirements:
        m = next(m for m in a.matches if m.requirement_id == r.id)
        label = "no evidence found" if m.status == "none" else m.status
        with st.expander(f"{icon[m.status]} {r.text}  ·  {r.importance}  ·  {label}"):
            st.caption(f"Job post: “{r.jd_quote}”")
            for bid in m.bullet_ids:
                st.markdown(f"**[{bid}]** _{bmap[bid].section}_ — {bmap[bid].text}")
            st.write(m.rationale)

with tab2:
    if not a.edits:
        st.info("No edits suggested. Your bullets already read well for the evidence found.")
    if a.skipped:
        st.warning(f"No safe rewrite could be produced for: {', '.join(a.skipped)}. Left unchanged.")
    for e in a.edits:
        with st.container(border=True):
            st.markdown(f"**{e.bullet_id}** · supports {', '.join(e.requirement_ids)} · status: `{e.decision}`")
            c1, c2 = st.columns(2)
            c1.markdown("**Original (source)**")
            c1.write(e.original)
            c2.markdown("**Suggested**")
            c2.write(e.suggested)
            st.caption(e.rationale)
            for f in e.soft_flags:
                st.warning(f)
            b1, b2, b3 = st.columns([1, 1, 6])
            if b1.button("Accept", key=f"a{e.id}", disabled=e.decision == "accepted"):
                db.set_decision(con, e.id, "accepted"); st.rerun()
            if b2.button("Reject", key=f"r{e.id}", disabled=e.decision == "rejected"):
                db.set_decision(con, e.id, "rejected"); st.rerun()

with tab3:
    n = sum(e.decision == "accepted" for e in a.edits)
    st.write(f"{n} accepted edit(s) will be applied. Pending and rejected edits keep your original wording.")
    st.download_button("Download resume draft (.md)", export.resume_markdown(lines, a),
                       file_name="resume_draft.md")
    st.download_button("Download review report (.md)", export.review_report(a), file_name="review_report.md")
    with st.expander("Preview"):
        st.code(export.resume_markdown(lines, a), language="markdown")
