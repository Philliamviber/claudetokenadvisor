# PR9 â€” FR-013 model recommendation per PR task type (closes #14)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR8) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Extend `backend/model_rec.py` (which already maps recommended-vs-actual model by task across sessions) to roll up per `pr_runs` row: classify each PR via `classify.py` (task types already include planning/implementation/code_review/security_review/testing/documentation/release/debugging/automation), attach recommended model, actual model used, and a mismatch flag.
- Add per-run potential-savings: sum notional cost that would shift if mismatched PRs used the recommended cheaper model (using `pricing.json` rates), exposed as a dollar estimate with the advisory-only caveat.
- Expose `GET /runs/{run_id}/model-recommendations` and extend the existing `/model-recommendations/by-task` to accept an optional `run_id`.
- Show per-PR task classification + recommended-vs-actual + run savings in the run UI.
- Add `backend/tests/test_model_rec_run.py` for the per-run rollup and savings math.

## Gate / precondition for this PR
PR2 green (`pr_runs`); `model_rec.py`/`classify.py` importable; pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_model_rec_run.py -q` passes, asserting a docs PR run on Opus is flagged as a mismatch with a positive savings estimate.
- TestClient `GET /runs/{run_id}/model-recommendations` returns per-PR task_type, recommended_model, actual model, has_mismatch, and a run-level `potential_savings_usd`.
- `gh issue close 14`; shows `CLOSED`.

## Handoff note from the plan
Per-run model guidance available alongside efficiency scoring in the run view.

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
       .orchestrator\outputs\pr9-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR10 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr9.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR10.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr9.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr9.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
