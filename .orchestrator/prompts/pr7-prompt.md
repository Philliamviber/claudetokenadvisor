# PR7 â€” FR-006 + FR-011 loop budget and run-level guardrails (closes #7, #12)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR6) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Extend `backend/runaway.py` to count, per session and per `pr_runs` row, implementation-review-fix cycles and subagent calls (from `command_events` Task tool_use rows), and persist `loop_count` into `pr_runs`; add config-able thresholds defaulting to max_fix_cycles 2, max_code_reviewer_calls 1, max_runtime_minutes_per_pr 15, max_notional_cost_per_pr 6.00.
- Add a `loop_budget` advisor rule (in `advisor.py`) that flags a PR/session exceeding the loop budget, reusing the `Recommendation` shape.
- Extend `backend/budgets.py`: the `automation_run` scope already exists; add run-level evaluation that maps a budget rule to a `runs` row, computes warn_at_percent 75 / stop_at_percent 100 status, identifies which PR crossed the threshold, and writes a machine-readable stop report (JSON) under `.orchestrator/` plus a resume-strategy advisory.
- Expose `GET /runs/{run_id}/budget-status` (warn/stop/which-PR) and ensure `/budget-rules/status` reflects run-level rules; surface loop_count + budget badges in the run UI.
- Add `backend/tests/test_loop_budget.py` and extend `backend/tests/test_budgets.py` for the run-level path.

## Gate / precondition for this PR
PR2 green (`pr_runs`), PR3 green (status) recommended; pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_loop_budget.py backend/tests/test_budgets.py -q` passes, asserting a synthetic run over cap reports the crossing PR and `over_budget=true`.
- TestClient `GET /runs/{run_id}/budget-status` returns `pct_used`, `warn`/`stop` booleans, and `crossing_pr_number`.
- A stop-report JSON is written and is valid JSON; advice text states the app advises only and cannot stop a live run.
- `gh issue close 7 && gh issue close 12`; both show `CLOSED`.

## Handoff note from the plan
`pr_runs.loop_count` populated and run budgets evaluable; PR8 uses loop_count + budget status as efficiency inputs.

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
       .orchestrator\outputs\pr7-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR8 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr7.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR8.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr7.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr7.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
