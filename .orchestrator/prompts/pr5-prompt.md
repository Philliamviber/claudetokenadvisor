# PR5 â€” FR-004 + FR-005 prompt encoding and truncation gates (closes #5, #6)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR4) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Add `backend/promptcheck.py` with pure deterministic functions: `scan_encoding(text)` flags replacement chars (U+FFFD), common mojibake sequences, broken bullets/arrows, and malformed markdown, returning count + locations + an ASCII-safe preview; `scan_truncation(text)` flags scope bullets ending in dangling conjunctions/commas/open parens or unbalanced markdown, returning a 0-1 truncation_score + the suspicious line + a blocking_reason.
- Add an additive `quality TEXT` (JSON) column to `prompts` via `_run_migrations`; store the latest scan summary there on ingest or on demand.
- Add routes `GET /prompts/{id}/safety` returning both scans, and a batch `GET /prompts/safety/summary` for counts above threshold; gate nothing live (advisory) but expose a `would_block` boolean for users who wire it into their own flow.
- In `frontend/src/pages/PromptDetail.tsx` highlight corrupted characters and the suspicious truncated line; show suggested ASCII-safe replacement.
- Add `backend/tests/test_promptcheck.py` with mojibake, clean, and mid-sentence-truncated fixtures.

## Gate / precondition for this PR
PR0 green (`quality` migration pattern available); pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_promptcheck.py -q` passes, asserting a known-mojibake string yields `encoding_warning_count > 0` and a clean string yields 0.
- TestClient `/prompts/{id}/safety` returns `encoding` and `truncation` blocks with `would_block` reflecting the threshold.
- `cd frontend && npm run build` succeeds.
- `gh issue close 5 && gh issue close 6`; both show `CLOSED`.

## Handoff note from the plan
`promptcheck.py` provides the deterministic checks PR6 aggregates into quality scoring.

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
       .orchestrator\outputs\pr5-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR6 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr5.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR6.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr5.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr5.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
