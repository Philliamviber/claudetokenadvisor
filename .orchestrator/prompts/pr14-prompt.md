# PR14 â€” Drag-in prompt live scorer (closes #17)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR13) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Add `POST /score-draft` to `backend/api.py` accepting `{prompt_text, model?}`; it runs the deterministic checks from `promptcheck.py` (PR6) always, and when an API key is configured also calls `reviewer.py`'s scorer on the pasted text (not persisted to `reviews`, since there is no `prompt_uuid`) returning score, verdict, issues, and rewrite_suggestions.
- Return a combined payload: deterministic score + check map, optional AI score (1-10) matching the existing rubric shape, and a single consolidated reworded-prompt suggestion field.
- Redact secrets via `redact.py` before any external call; degrade cleanly to deterministic-only with no key.
- Add a new top section on `frontend/src/pages/Advisor.tsx` (or a dedicated "Score a draft" card on the dashboard): a textarea to paste a prompt, a model selector (sonnet/opus), a Score button, the resulting score + issues, and a "Suggested rewrite" field below the review output.
- Add `backend/tests/test_score_draft.py` covering the deterministic-only path (no key) and the request/response shape.

## Gate / precondition for this PR
PR6 green (`promptcheck.score_quality`) ; `reviewer.py` importable; pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_score_draft.py -q` passes, asserting `POST /score-draft` with no API key returns a deterministic score + check map and a null/omitted AI block without error.
- TestClient `POST /score-draft` with sample text returns a numeric deterministic score and a `suggested_rewrite` field.
- `cd frontend && npm run build` succeeds; pasting a prompt and clicking Score renders score + suggestions.
- `gh issue close 17`; shows `CLOSED`.

## Handoff note from the plan
Final PR - users can score a draft prompt before running it; all 17 issues resolved.

## How to work
- Implement the scope on the current branch. Make focused commits.
- If this PR involves an implement->review->fix loop, you MAY call the
  code-reviewer subagent INSIDE that loop only. Do not run a second, parallel
  review pass â€” one bounded loop, then stop.
- Stay strictly inside this PR's scope. Do not start the next milestone.

## REQUIRED OUTPUTS (the orchestrator gates on these â€” not on your prose)
Write these to the orchestrator working directory inside this repo
(.orchestrator\outputs and .orchestrator\flags):

1. A verbose audit report at:
       .orchestrator\outputs\pr14-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything (none - final PR) must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr14.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for (none - final PR).
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr14.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr14.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
