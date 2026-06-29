# PR10 â€” FR-014 prompt boilerplate deduplication advisor (closes #15)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR9) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Add `backend/dedup.py` that hashes normalized prompt sections (split on blank lines / markdown headers) across `prompts`, finds sections repeated across many prompts, and estimates repeated token cost (token count * occurrences * representative rate from `pricing.json`).
- For each repeated section, suggest the exact content to move into shared context (CLAUDE.md / plan.md / a shared prompt prefix) with the estimated token + notional-cost saving.
- Expose `GET /advisor/boilerplate` returning ranked repeated sections with `repeated_token_count`, occurrence count, and the move-to suggestion; integrate into the `recommendations` feed via `advisor.py`.
- Surface the top repeated sections + savings in `frontend/src/pages/Advisor.tsx`.
- Add `backend/tests/test_dedup.py` with fixtures containing an identical boilerplate block across several prompts.

## Gate / precondition for this PR
PR0 green; `prompts` populated; pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_dedup.py -q` passes, asserting a block repeated in N prompts is detected with `occurrences == N` and a positive `repeated_token_count`.
- TestClient `GET /advisor/boilerplate` returns ranked sections each with a concrete move-to suggestion and estimated saving.
- `cd frontend && npm run build` succeeds.
- `gh issue close 15`; shows `CLOSED`.

## Handoff note from the plan
Boilerplate savings surfaced in the advisor feed.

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
       .orchestrator\outputs\pr10-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR11 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr10.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR11.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr10.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr10.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
