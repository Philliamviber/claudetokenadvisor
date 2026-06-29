# PR8 â€” FR-008 per-PR efficiency scoring (closes #9)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR7) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Add `backend/efficiency.py` computing a 1-10 efficiency score per `pr_runs` row, normalizing cost_per_pr, tokens_per_pr, runtime_minutes, cache_hit_ratio (PR4), review_score, status (PR3), redflag_status, and loop_count (PR7) against the run's peers; document the formula and weights inline.
- Persist into `pr_runs.efficiency_score`; flag the top-3 most expensive and least efficient PRs in a run; add an advisor explanation of why a PR scored poorly via `advisor.py`.
- Expose efficiency_score + outlier flags on `GET /runs/{run_id}`; add `GET /runs/{run_id}/efficiency` returning the ranked list with per-PR rationale.
- Surface the ranked PRs + score in the run detail UI (extend PR11's page, or Advisor page if earlier).
- Add `backend/tests/test_efficiency.py` asserting a cheap clean green PR outscores an expensive red looping PR.

## Gate / precondition for this PR
PR4 green (cache/cost inputs), PR7 green (loop_count) ; pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_efficiency.py -q` passes, asserting monotonic ordering on the synthetic fixture and scores bounded to 1-10.
- TestClient `GET /runs/{run_id}/efficiency` returns ranked PRs each with a numeric score and a rationale string; top-3 expensive/inefficient flags are present.
- `gh issue close 9`; shows `CLOSED`.

## Handoff note from the plan
`pr_runs.efficiency_score` populated; the run timeline (PR11) can color PRs by efficiency.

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
       .orchestrator\outputs\pr8-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR9 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr8.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR9.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr8.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr8.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
