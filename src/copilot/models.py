"""Typed schemas shared by every step of the review flow."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Bullet(BaseModel):
    """One citable line of the resume. IDs are assigned by code, never by the LLM."""

    id: str  # b1, b2, ...
    section: str
    line_no: int  # index into resume lines, used for export
    prefix: str  # list marker kept verbatim ("- ", "* ", "")
    text: str
    editable: bool = True  # False for titles/table rows: citable as evidence, never rewritten


# ---- LLM output shapes -------------------------------------------------------
class ExtractedReq(BaseModel):
    text: str = Field(description="One atomic requirement, short and concrete.")
    importance: Literal["must", "nice"]
    jd_quote: str = Field(description="Exact words copied from the job description that support this requirement.")


class RequirementList(BaseModel):
    requirements: list[ExtractedReq]


class ReqMatch(BaseModel):
    requirement_id: str
    status: Literal["strong", "partial", "none"] = Field(
        description="strong: a bullet directly shows it. partial: related but not the same. none: no evidence."
    )
    bullet_ids: list[str] = Field(default_factory=list, description="IDs of supporting bullets. Empty iff status is none.")
    rationale: str = Field(description="One sentence on why these bullets do or do not satisfy the requirement.")


class MatchResult(BaseModel):
    matches: list[ReqMatch]


class EditSuggestion(BaseModel):
    suggested: str | None = Field(
        description="Rewritten bullet text, or null if the bullet already reads well for this role."
    )
    rationale: str = Field(description="What changed and why (emphasis, wording, ordering only).")


# ---- Pipeline records --------------------------------------------------------
class Requirement(BaseModel):
    id: str  # r1, r2, ...
    text: str
    importance: Literal["must", "nice"]
    jd_quote: str


class Edit(BaseModel):
    bullet_id: str
    requirement_ids: list[str]
    original: str
    suggested: str
    rationale: str
    soft_flags: list[str] = Field(default_factory=list)
    decision: Literal["pending", "accepted", "rejected"] = "pending"
    id: int | None = None


class Analysis(BaseModel):
    bullets: list[Bullet]
    requirements: list[Requirement]
    matches: list[ReqMatch]
    edits: list[Edit]
    skipped: list[str] = Field(default_factory=list)  # bullets where no safe edit could be produced
