# PR2 â€” FR-002 PR run grouping across spawned sessions (closes #3)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR1) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Add `backend/runs.py` that reconstructs orchestration runs from data already in the DB plus, when present, the repo's `.orchestrator/` artifacts.
- Authoritative path: when `<repo>/.orchestrator/prompts/pr<N>.md` and `flags/*flagpr<N>.md` exist, derive one `runs` row and one `pr_runs` row per PR, linking each PR to the Claude Code `session_id(s)` whose `cwd` matches the repo and whose timestamps fall in that PR's window; set `source='orchestrator'`.
- Inferred path (no `.orchestrator/`): cluster non-lifecycle sessions sharing `repo_name` + `git_branch` into a run when consecutive starts are under a 30-minute gap; number `pr_number` by order; set `source='inferred'`, `flag_status='unknown'`.
- Persist via `upsert_run` / `upsert_pr_run`; roll up `pr_runs.notional_cost`, `total_tokens`, `runtime_minutes` from member sessions, and `runs.total_notional_cost` / `pr_count` from member PRs.
- Add routes `GET /runs` (rollup list, newest-first) and `GET /runs/{run_id}` (parent + child `pr_runs` with cost, tokens, runtime, review_score, status) reusing the existing `_rows_to_list` helper; distinguish initial-prompt cost from total PR cost in the child rows.
- Add `backend/tests/test_runs.py` with synthetic sessions for both the orchestrator and inferred paths.

## Gate / precondition for this PR
PR1 green; `runs`/`pr_runs` tables exist; pytest green.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests/test_runs.py -q` passes, asserting a synthetic 20-PR fixture yields one parent run with 20 child `pr_runs`.
- TestClient `GET /runs` returns at least the synthetic run; `GET /runs/{run_id}` returns child rows each carrying `notional_cost`, `total_tokens`, `runtime_minutes`, and `pr_number`.
- Inferred-path test produces `source='inferred'` and `flag_status='unknown'` rows without crashing when `.orchestrator/` is absent.
- `gh issue close 3`; `gh issue view 3 --json state` shows `CLOSED`.

## Handoff note from the plan
`runs`/`pr_runs` populated; PR3 fills `flag_status`/`status`, PR8 fills `efficiency_score`, PR11 renders the timeline.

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
       .orchestrator\outputs\pr2-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR3 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr2.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR3.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr2.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr2.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
