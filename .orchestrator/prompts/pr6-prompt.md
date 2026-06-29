# PR6 â€” FR-010 prompt quality regression checks (closes #11)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR5) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Extend `backend/promptcheck.py` with `score_quality(text)` running deterministic checks: has_single_pr_scope, has_acceptance_criteria, has_gate_or_precondition, has_stop_condition, has_loop_budget, has_encoding_artifacts (from PR5), has_truncation_risk (from PR5), has_repeated_boilerplate; return a per-check pass/fail map, a 0-10 deterministic score, and rewrite suggestions - no LLM call.
- Persist the check map + score into the `prompts.quality` JSON column; expose `GET /prompts/{id}/quality` and a `GET /quality/trends` route returning average deterministic score over time (weekly buckets).
- Keep AI review (`reviewer.py`) strictly optional and unchanged: deterministic warnings must render with no API key.
- In `frontend/src/pages/PromptDetail.tsx` show the check list + deterministic score; add a quality-trend line to `frontend/src/pages/Stats.tsx`.
- Add `backend/tests/test_quality.py` covering each check and the trend aggregation.

## Gate / precondition for this PR
PR5 green (`promptcheck.py` + `quality` column exist); pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_quality.py -q` passes, asserting a prompt missing acceptance criteria fails `has_acceptance_criteria` and scores lower than a complete one.
- TestClient `/prompts/{id}/quality` returns the check map with no API key configured; `/quality/trends` returns time-bucketed averages.
- `cd frontend && npm run build` succeeds.
- `gh issue close 11`; shows `CLOSED`.

## Handoff note from the plan
Deterministic prompt quality score feeds PR8 efficiency inputs and PR10 boilerplate detection.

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
       .orchestrator\outputs\pr6-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR7 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr6.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR7.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr6.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr6.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
