"""Local SQLite persistence for drafts and accept/reject decisions."""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from .models import Analysis, Edit

DB_PATH = Path(os.environ.get("COPILOT_DB", Path.home() / ".jobhunt-copilot" / "drafts.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS drafts (
  id INTEGER PRIMARY KEY, created_at TEXT DEFAULT CURRENT_TIMESTAMP, title TEXT,
  resume_lines TEXT NOT NULL, jd_text TEXT NOT NULL, analysis TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS edits (
  id INTEGER PRIMARY KEY, draft_id INTEGER NOT NULL REFERENCES drafts(id),
  bullet_id TEXT, requirement_ids TEXT, original TEXT, suggested TEXT, rationale TEXT,
  soft_flags TEXT, decision TEXT NOT NULL DEFAULT 'pending');
"""


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    p = Path(path or DB_PATH)
    if str(p) != ":memory:":
        p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p))
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def save_draft(con, title: str, lines: list[str], jd_text: str, a: Analysis) -> int:
    cur = con.execute(
        "INSERT INTO drafts(title, resume_lines, jd_text, analysis) VALUES (?,?,?,?)",
        (title, json.dumps(lines), jd_text, a.model_dump_json()),
    )
    did = cur.lastrowid
    for e in a.edits:
        con.execute(
            "INSERT INTO edits(draft_id,bullet_id,requirement_ids,original,suggested,rationale,soft_flags)"
            " VALUES (?,?,?,?,?,?,?)",
            (did, e.bullet_id, json.dumps(e.requirement_ids), e.original, e.suggested, e.rationale,
             json.dumps(e.soft_flags)),
        )
    con.commit()
    return did


def list_drafts(con):
    return con.execute("SELECT id, title, created_at FROM drafts ORDER BY id DESC").fetchall()


def load_draft(con, draft_id: int):
    """Returns (title, lines, jd_text, Analysis with edits carrying live decisions)."""
    row = con.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
    a = Analysis.model_validate_json(row["analysis"])
    a.edits = [
        Edit(id=r["id"], bullet_id=r["bullet_id"], requirement_ids=json.loads(r["requirement_ids"]),
             original=r["original"], suggested=r["suggested"], rationale=r["rationale"],
             soft_flags=json.loads(r["soft_flags"]), decision=r["decision"])
        for r in con.execute("SELECT * FROM edits WHERE draft_id=? ORDER BY id", (draft_id,))
    ]
    return row["title"], json.loads(row["resume_lines"]), row["jd_text"], a


def set_decision(con, edit_id: int, decision: str) -> None:
    assert decision in {"pending", "accepted", "rejected"}
    con.execute("UPDATE edits SET decision=? WHERE id=?", (decision, edit_id))
    con.commit()
