# PR0 â€” Shared contracts and run-grouping data model

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by (none - initial repo)) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Create repo-root `CLAUDE.md` documenting the contracts in section 2 of this plan: advisory-only and notional-cost principles, the run/pr_runs data model, the `.orchestrator/flags` STATUS convention, the test/build commands, the issue-closing protocol, and the additive-migration rule.
- Add two additive tables in `backend/db.py` DDL plus `_run_migrations`: `runs(run_id TEXT PRIMARY KEY, repo TEXT, branch TEXT, start_time TEXT, end_time TEXT, pr_count INTEGER, total_notional_cost REAL, status TEXT, source TEXT)` and `pr_runs(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, pr_number INTEGER, session_id TEXT, repo TEXT, branch TEXT, flag_status TEXT, status TEXT, review_score INTEGER, notional_cost REAL, total_tokens INTEGER, runtime_minutes REAL, loop_count INTEGER, efficiency_score REAL)`.
- Add indexes `idx_pr_runs_run ON pr_runs(run_id)` and `idx_pr_runs_session ON pr_runs(session_id)`; make every table/index creation `IF NOT EXISTS` so a second init is a no-op.
- Add idempotent upsert helpers `upsert_run(conn, run)` and `upsert_pr_run(conn, pr_run)` keyed on `run_id` / `(run_id, pr_number)`, following the existing `ON CONFLICT DO UPDATE` style.
- Do not change any existing route or existing table column; existing tests must pass unchanged.

## Gate / precondition for this PR
Clean working tree on a fresh build branch; `python -m pytest backend/tests -q` is green before edits.

## Acceptance â€” you must be able to demonstrate
- `python -c "import backend.db as d; d.init_db(); d.init_db(); print('idempotent ok')"` runs without error.
- `python -c "import backend.db as d,sqlite3; d.init_db(); c=d.get_conn(); t={r[0] for r in c.execute(\"select name from sqlite_master where type='table'\")}; assert {'runs','pr_runs'} <= t, t; print('tables ok')"` prints `tables ok`.
- `python -m pytest backend/tests -q` passes with no regressions.
- Repo-root `CLAUDE.md` exists and mentions advisory-only, the `pr_runs` model, and the `STATUS: GREEN` flag convention.

## Handoff note from the plan
Later PRs read conventions from `CLAUDE.md` and persist rollups into `runs`/`pr_runs` via the new upsert helpers.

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
       .orchestrator\outputs\pr0-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR1 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr0.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR1.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr0.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr0.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
