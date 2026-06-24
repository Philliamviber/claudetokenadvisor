# PR0 â€” Test harness + CI safety net

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor — Advisor Orchestration Run-Sequence**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by (none - initial repo)) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: plan.md)

## Your scope (do ONLY this)
- Create `backend/tests/` (pytest) with synthetic JSONL fixtures; author `test_parser.py`,
- Add `.github/workflows/ci.yml` running `pytest` (backend) + `tsc -b`/`eslint` (frontend) on PRs,
- See plans/consolidated-advisor-plan.md §Phase 0 for rationale.

## Gate / precondition for this PR
Clean working tree on a feature branch (e.g. `advisor-v2`); existing app runs.

## Acceptance â€” you must be able to demonstrate
- `python -m pytest backend/tests -q` passes against synthetic fixtures.
- Each model's per-turn cost is asserted against a hand-computed value.
- CI runs pytest + frontend typecheck/lint on PRs; no real transcript or secret literal under `tests/`.

## Handoff note from the plan
Green suite is the regression gate for every later PR; fixtures live under `backend/tests/`.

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
