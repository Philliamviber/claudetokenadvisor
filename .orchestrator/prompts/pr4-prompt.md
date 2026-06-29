# PR4 â€” FR-003 + FR-007 cost split and cache economics (closes #4, #8)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR3) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Extend the prompt drill-down: in `backend/api.py` `/prompts/{id}` add an `initial_prompt_share` block giving the prompt's notional cost, its parent session's total notional cost, and the percentage share, with a `flag_optimize_loop` boolean true when the initial prompt is under 10% of session cost.
- Add cache-economics aggregates: a `GET /cache-economics` route (and a per-run variant on `GET /runs/{run_id}`) returning cache_read_tokens, cache_write_5m/1h tokens, cache hit ratio (cache_read / total), and the repeated cache-write cost across a run's fresh sessions, reusing `pricing.compute_turn_cost`.
- Add an advisor rule in `backend/advisor.py` that explains whether cache behavior is healthy and estimates repeated fresh-session overhead, following the existing `Recommendation` shape and `save_recommendation` flow.
- In `frontend/src/pages/PromptDetail.tsx` show the initial-vs-session share; add a "Cache economics" `ChartCard` to `frontend/src/pages/Stats.tsx` (reuse Recharts + `fmtTokens`/`fmtCost`).
- Add `backend/tests/test_cost_split.py` and `backend/tests/test_cache_econ.py` with hand-computed expectations.

## Gate / precondition for this PR
PR1 green (lifecycle-clean totals); `cost_breakdown` present on `/prompts/{id}`; pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_cost_split.py backend/tests/test_cache_econ.py -q` passes.
- TestClient `/prompts/{id}` includes `initial_prompt_share` with `pct_of_session` and `flag_optimize_loop`; `/cache-economics` returns a numeric `cache_hit_ratio`.
- `cd frontend && npm run build` succeeds.
- `gh issue close 4 && gh issue close 8`; both show `CLOSED`.

## Handoff note from the plan
Cache + cost-split metrics available as efficiency-score inputs for PR8.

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
       .orchestrator\outputs\pr4-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR5 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr4.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR5.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr4.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr4.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
