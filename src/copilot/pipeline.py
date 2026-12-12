"""Structured review flow: extract requirements -> match evidence -> suggest edits.

Every LLM output is validated in code before it is accepted. A violation raises
ModelRetry (the model gets the error and tries again); if retries run out, the
step degrades safely (requirement => "no evidence", bullet => no suggestion).
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from pydantic_ai import Agent, ModelRetry, NativeOutput, RunContext
from pydantic_ai.exceptions import UnexpectedModelBehavior

from . import guard
from .models import (
    Analysis, Bullet, Edit, EditSuggestion, ExtractedReq, MatchResult, ReqMatch,
    Requirement, RequirementList,
)
from .parse import segment

DEFAULT_MODEL = os.environ.get("COPILOT_MODEL", "anthropic:claude-opus-5-5")

HONESTY = (
    "You are an honest resume reviewer. Never invent, infer or embellish experience. "
    "Only use facts that are literally present in the text you are given."
)

EXTRACT_PROMPT = HONESTY + """
Extract the concrete requirements from the job description as a checklist.
- One atomic requirement per item (a skill, tool, responsibility, credential or years-of-experience bar).
- importance: "must" if the post says required/must/you will; "nice" if preferred/bonus/plus.
- jd_quote must be copied EXACTLY from the job description.
- Skip company boilerplate, benefits and culture statements."""

MATCH_PROMPT = HONESTY + """
For each requirement, decide whether the resume contains evidence for it.
- strong: a bullet directly demonstrates it. partial: adjacent or weaker evidence. none: nothing relevant.
- Cite bullets only by the IDs given. Use status "none" with no bullet_ids when there is no evidence;
  do not stretch a loosely related bullet to fill a gap. Return exactly one match per requirement."""

EDIT_PROMPT = HONESTY + """
Rewrite ONE resume bullet so it reads well for the given job requirements.
You may reorder, tighten, and choose stronger verbs, and foreground details already in the bullet.
You may NOT add numbers, tools, technologies, employers, scope, outcomes or any claim that is not in the
original bullet. Do not copy keywords from the requirements unless the bullet already says them.
If the bullet already reads well, return suggested = null."""


@dataclass
class MatchDeps:
    req_ids: set[str]
    bullet_ids: set[str]


@dataclass
class EditDeps:
    original: str
    req_texts: list[str]


@dataclass
class JDDeps:
    jd_text: str


def build_agents(model):
    extract = Agent(model, output_type=NativeOutput(RequirementList), system_prompt=EXTRACT_PROMPT,
                    deps_type=JDDeps, retries=3)
    match = Agent(model, output_type=NativeOutput(MatchResult), system_prompt=MATCH_PROMPT,
                  deps_type=MatchDeps, retries=3)
    edit = Agent(model, output_type=NativeOutput(EditSuggestion), system_prompt=EDIT_PROMPT,
                 deps_type=EditDeps, retries=3)

    @extract.output_validator
    def _check_extract(ctx: RunContext[JDDeps], out: RequirementList) -> RequirementList:
        bad = [r.jd_quote for r in out.requirements if not guard.is_verbatim(r.jd_quote, ctx.deps.jd_text)]
        if bad:
            raise ModelRetry(f"These jd_quote values are not verbatim from the job description: {bad}. "
                             "Copy the exact words or drop the requirement.")
        if not out.requirements:
            raise ModelRetry("No requirements extracted.")
        return out

    @match.output_validator
    def _check_match(ctx: RunContext[MatchDeps], out: MatchResult) -> MatchResult:
        d, errs = ctx.deps, []
        seen = [m.requirement_id for m in out.matches]
        if set(seen) != d.req_ids or len(seen) != len(d.req_ids):
            errs.append(f"need exactly one match for each of {sorted(d.req_ids)}; got {seen}")
        for m in out.matches:
            unknown = [b for b in m.bullet_ids if b not in d.bullet_ids]
            if unknown:
                errs.append(f"{m.requirement_id}: unknown bullet ids {unknown}")
            if m.status == "none" and m.bullet_ids:
                errs.append(f"{m.requirement_id}: status none must have empty bullet_ids")
            if m.status != "none" and not m.bullet_ids:
                errs.append(f"{m.requirement_id}: status {m.status} must cite at least one bullet")
        if errs:
            raise ModelRetry("; ".join(errs))
        return out

    @edit.output_validator
    def _check_edit(ctx: RunContext[EditDeps], out: EditSuggestion) -> EditSuggestion:
        if out.suggested is None:
            return out
        v = guard.check_edit(ctx.deps.original, out.suggested, ctx.deps.req_texts)
        if not v.ok:
            raise ModelRetry("Rejected: " + "; ".join(v.hard) +
                             ". Rewrite using only facts in the original bullet, or return null.")
        return out

    return extract, match, edit


def _render_bullets(bullets: list[Bullet]) -> str:
    return "\n".join(f"[{b.id}] ({b.section}) {b.text}" for b in bullets)


def analyze(resume_md: str, jd_text: str, model=DEFAULT_MODEL) -> tuple[list[str], Analysis]:
    lines, bullets = segment(resume_md)
    if not bullets:
        raise ValueError("No resume bullets found; check the parsed resume text.")
    extract, match, edit = build_agents(model)

    # 1. requirements (quotes verified against the JD)
    raw: list[ExtractedReq] = extract.run_sync(
        f"JOB DESCRIPTION:\n{jd_text}", deps=JDDeps(jd_text)
    ).output.requirements
    reqs = [Requirement(id=f"r{i}", **r.model_dump()) for i, r in enumerate(raw, 1)]

    # 2. evidence matching (bullet ids verified to exist); failure => everything "no evidence"
    prompt = "REQUIREMENTS:\n" + "\n".join(f"[{r.id}] ({r.importance}) {r.text}" for r in reqs) \
             + "\n\nRESUME BULLETS:\n" + _render_bullets(bullets)
    try:
        matches = match.run_sync(
            prompt, deps=MatchDeps({r.id for r in reqs}, {b.id for b in bullets})
        ).output.matches
    except UnexpectedModelBehavior:
        matches = [ReqMatch(requirement_id=r.id, status="none", bullet_ids=[],
                            rationale="Matching could not be validated; treated as no evidence.") for r in reqs]
    matches.sort(key=lambda m: int(m.requirement_id[1:]))

    # 3. edits: one call per supported bullet, guarded against invented facts
    by_bullet: dict[str, list[str]] = {}
    for m in matches:
        for bid in m.bullet_ids:
            by_bullet.setdefault(bid, []).append(m.requirement_id)
    bmap, rmap = {b.id: b for b in bullets}, {r.id: r for r in reqs}
    edits: list[Edit] = []
    skipped: list[str] = []
    for bid, rids in by_bullet.items():
        if not bmap[bid].editable:
            continue
        b, texts = bmap[bid], [rmap[r].text for r in rids]
        try:
            s = edit.run_sync(
                "REQUIREMENTS THIS BULLET SUPPORTS:\n" + "\n".join(f"- {t}" for t in texts)
                + f"\n\nORIGINAL BULLET:\n{b.text}",
                deps=EditDeps(b.text, texts),
            ).output
        except UnexpectedModelBehavior:
            skipped.append(bid)
            continue
        if s.suggested is None or guard.norm(s.suggested) == guard.norm(b.text):
            continue
        v = guard.check_edit(b.text, s.suggested, texts)
        edits.append(Edit(bullet_id=bid, requirement_ids=rids, original=b.text,
                          suggested=s.suggested.strip(), rationale=s.rationale, soft_flags=v.soft))
    return lines, Analysis(bullets=bullets, requirements=reqs, matches=matches, edits=edits, skipped=skipped)
