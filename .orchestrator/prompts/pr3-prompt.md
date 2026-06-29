# PR3 â€” FR-009 outcome tracking for PR sessions (closes #10)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR2) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Extend `backend/runs.py` with a flag-file parser that reads `<repo>/.orchestrator/flags/greenflagpr<N>.md` and `redflagpr<N>.md`, treating a first line of `STATUS: GREEN` / `STATUS: RED` as authoritative; tolerate missing/malformed files (skip, do not abort).
- Map each PR to `pr_runs.flag_status` (green/red/unknown) and `pr_runs.status` (success when green, redflag when red, blocked when a known-blocking marker is found, else unknown).
- Compute and expose run-level delivery metrics: cost per successful PR and cost per failed PR, plus counts by status.
- Add fields to `GET /runs/{run_id}` (per-PR `flag_status`, `status`, and the cost-per-outcome rollups) and surface status badges in the run detail view of `frontend/src/pages/` (extend the run UI shipped/extended around PR11; if PR11 not yet present, expose via the Advisor or Sessions page).
- Add `backend/tests/test_outcomes.py`: green/red/missing flag fixtures map to the correct status and cost-per-outcome math.

## Gate / precondition for this PR
PR2 green; `pr_runs` populated by `runs.py`; pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_outcomes.py -q` passes including a missing-flag-file case.
- TestClient `GET /runs/{run_id}` returns per-PR `status` in {success, redflag, blocked, unknown} and non-null cost-per-successful-PR when at least one green PR exists.
- `gh issue close 10`; `gh issue view 10 --json state` shows `CLOSED`.

## Handoff note from the plan
Per-PR outcomes available; PR12 builds redflag-first summaries, PR8 uses `status` as an efficiency input.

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
       .orchestrator\outputs\pr3-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR4 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr3.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR4.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr3.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr3.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
