# Honest Job-Hunt Copilot

Resume + job post → Docling parse → requirement checklist → evidence matching → guarded edit suggestions → your accept/reject → exported draft (nothing is submitted).

```bash
uv sync --python 3.12
export ANTHROPIC_API_KEY=...            # or set COPILOT_MODEL to any PydanticAI model string
uv run streamlit run app.py
uv run pytest
```

## How it stays honest
- Bullet IDs are assigned by code; the LLM can only cite IDs that exist (validated, retried on error).
- Requirement quotes must be verbatim substrings of the job post.
- No evidence ⇒ "no evidence found", and no edit is ever generated for that requirement.
- Edits are rejected in code (`guard.py`) if they add numbers, quantity words or named terms absent from the original bullet; words borrowed from the job post are shown as warnings.
- Only edits you accept are applied to the export. Drafts and decisions live in `~/.jobhunt-copilot/drafts.db`.
