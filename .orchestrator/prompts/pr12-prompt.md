# PR12 â€” FR-015 redflag-first failure reporting (closes #16)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR11) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Add `backend/failures.py` that, for each red/blocked `pr_runs` row (PR3), produces a compact one-line reason from the redflag file body and any failed acceptance markers, plus a recommended human next action.
- Expose `GET /runs/{run_id}/failures` returning, redflag-first, each failed PR with: one_line_reason, recommended_action, and links (ids) to the detailed prompt/session; include all redflags in a run-level summary.
- Surface a "Failures" panel at the top of the run view (Timeline/run detail) listing failed PRs before successful ones, each linking to its prompt/session.
- Add `backend/tests/test_failures.py` with a red-flag fixture asserting a non-empty one-line reason and a recommended action.

## Gate / precondition for this PR
PR3 green (outcomes/status), PR11 green (run view) recommended; pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_failures.py -q` passes.
- TestClient `GET /runs/{run_id}/failures` returns redflag-first entries each with `one_line_reason`, `recommended_action`, and a session/prompt link id; the run summary lists every redflag.
- `cd frontend && npm run build` succeeds.
- `gh issue close 16`; shows `CLOSED`.

## Handoff note from the plan
Failure triage complete; overnight runs are reviewable at a glance.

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
       .orchestrator\outputs\pr12-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR13 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr12.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR13.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr12.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr12.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
