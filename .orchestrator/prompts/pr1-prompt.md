# PR1 â€” FR-001 filter zero-token lifecycle sessions (closes #2)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR0) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Add an additive `is_lifecycle INTEGER DEFAULT 0` column to `sessions` via `_run_migrations` (existence-checked).
- In `backend/sessions.py`, during session rollup mark `is_lifecycle = 1` when the session's assistant token total is 0 and `notional_cost` is null or 0; persist it through `upsert_session`.
- In `backend/api.py`, exclude lifecycle sessions by default from `/sessions`, `/stats`, and `/windows` aggregates; accept `?include_lifecycle=true` to include them; add a `lifecycle_count` integer to the `/stats` response.
- In `frontend/src/api.ts` add the `include_lifecycle` param and a `lifecycle_count` field; in `frontend/src/pages/Sessions.tsx` (and the Dashboard totals) show "Lifecycle/empty sessions: N (show)" with the toggle defaulting to hidden.
- Add `backend/tests/test_lifecycle.py` covering: a zero-token session is flagged, excluded by default, included when the flag is set, and totals shift accordingly.

## Gate / precondition for this PR
PR0 green; `is_lifecycle` migration present; `python -m pytest backend/tests -q` green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_lifecycle.py -q` passes.
- A TestClient call to `/stats` returns an integer `lifecycle_count`, and `/sessions` returns fewer rows by default than with `?include_lifecycle=true` when lifecycle rows exist.
- `cd frontend && npm run build` succeeds.
- `gh issue close 2` run after the above pass; `gh issue view 2 --json state` shows `CLOSED`.

## Handoff note from the plan
Default analytics are lifecycle-clean; PR2 correlation can rely on real-usage sessions.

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
       .orchestrator\outputs\pr1-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR2 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr1.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR2.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr1.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr1.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
