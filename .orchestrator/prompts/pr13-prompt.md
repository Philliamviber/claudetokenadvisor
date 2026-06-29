# PR13 â€” API estimate reconciliation (closes #1)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR12) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Add an additive `api_usage` table in `backend/db.py` per issue #1 DDL (id, timestamp, model, input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens, cost_usd, source DEFAULT 'review') plus `idx_api_usage_ts`.
- In `backend/reviewer.py`, after `client.messages.create(...)` capture `response.usage`, cost it via `pricing.compute_turn_cost`, and insert a row into `api_usage` wrapped in try/except so a logging failure never breaks the review.
- Add `GET /api/usage` (over_time + by_model + totals from real review calls) and `GET /api/cost-estimate` (basis + daily/weekly/monthly projection + by_model + by_workspace from transcript tokens * real `pricing.json` rates); `?review=true` adds an AI narrative gated on a configured key, degrading to `ai_narrative=null` on any failure.
- In `frontend/src/api.ts` add `getApiUsage()` / `getCostEstimate()` + types; in `frontend/src/pages/Stats.tsx` add an additive "API Usage & Cost" section (actual-spend chart + estimate card with empty states), leaving existing notional/subscription charts unchanged.
- Add `backend/tests/test_api_usage.py` covering insert-on-review, `/api/usage` totals, and `/api/cost-estimate` numeric projection with no key (ai_narrative null).

## Gate / precondition for this PR
PR0 green; `reviewer.py` + `pricing.compute_turn_cost` importable; pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_api_usage.py -q` passes, including the no-key numeric-estimate path (`ai_narrative` is null, numbers still present).
- TestClient `GET /api/usage` returns `over_time`/`by_model`/`totals`; `GET /api/cost-estimate?window_days=30` returns daily/weekly/monthly USD.
- `cd frontend && npm run build` succeeds; no new package dependencies were added.
- `gh issue close 1`; shows `CLOSED`.

## Handoff note from the plan
Real-vs-estimated API cost surfaced on Stats; reconciliation independent of subscription view.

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
       .orchestrator\outputs\pr13-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR14 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr13.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR14.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr13.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr13.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
