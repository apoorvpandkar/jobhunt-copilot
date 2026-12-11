"""Deterministic honesty checks. No LLM involved, so they can't be talked around.

A suggested edit may reword, reorder and re-emphasise a bullet. It may NOT add
new numbers, new named tools/employers/technologies, or quantity claims.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_NUM = re.compile(r"\d+(?:[.,]\d+)*")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9+#]*")
_QUANT = {
    "dozen", "dozens", "hundred", "hundreds", "thousand", "thousands", "million", "millions",
    "billion", "double", "doubled", "triple", "tripled", "half", "twice", "thrice",
}
_STOP = {
    "with", "that", "this", "from", "have", "been", "were", "their", "into", "using", "used",
    "across", "which", "will", "your", "through", "while", "strong", "ability", "experience",
    "work", "working", "team", "teams", "years", "year", "must", "nice", "plus", "preferred",
}


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().casefold()


def is_verbatim(quote: str, source: str) -> bool:
    return bool(quote.strip()) and norm(quote) in norm(source)


def _numbers(s: str) -> set[str]:
    return {n.replace(",", "") for n in _NUM.findall(s)}


def _words(s: str) -> list[str]:
    return _WORD.findall(s)


@dataclass
class Verdict:
    hard: list[str] = field(default_factory=list)  # edit must be rejected / regenerated
    soft: list[str] = field(default_factory=list)  # shown to the user as warnings

    @property
    def ok(self) -> bool:
        return not self.hard


def check_edit(original: str, suggested: str, requirement_texts: list[str]) -> Verdict:
    v = Verdict()
    orig_words = {w.casefold() for w in _words(original)}

    new_nums = _numbers(suggested) - _numbers(original)
    if new_nums:
        v.hard.append(f"introduces numbers not in the original bullet: {sorted(new_nums)}")

    sug_words = _words(suggested)
    new_quant = {w.casefold() for w in sug_words} & _QUANT - orig_words
    if new_quant:
        v.hard.append(f"introduces quantity claims not in the original: {sorted(new_quant)}")

    # Capitalised / camelCase words past the first position are almost always
    # names (tools, employers, products). They must already exist in the bullet.
    new_terms = [
        w for i, w in enumerate(sug_words)
        if i > 0 and any(c.isupper() for c in w) and w.casefold() not in orig_words
    ]
    if new_terms:
        v.hard.append(f"introduces named terms not in the original: {sorted(set(new_terms))}")

    req_words = {w.casefold() for t in requirement_texts for w in _words(t) if len(w) >= 4} - _STOP
    borrowed = sorted(
        {w.casefold() for w in sug_words if len(w) >= 4}
        & req_words
        - orig_words
    )
    if borrowed:
        v.soft.append(f"uses words that appear in the job post but not in your bullet: {borrowed}. Confirm they are true.")

    if len(suggested) > 1.6 * len(original) + 20:
        v.soft.append("noticeably longer than the original; check nothing was added")
    return v
