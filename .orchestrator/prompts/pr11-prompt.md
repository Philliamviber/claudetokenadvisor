# PR11 â€” FR-012 scheduler/run timeline visualization (closes #13)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR10) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: new60plan.md)

## Your scope (do ONLY this)
- Add a `frontend/src/pages/Timeline.tsx` route (and nav entry in `frontend/src/components/Nav.tsx`) that calls `GET /runs` and `GET /runs/{run_id}` and renders a per-run timeline: each PR as a bar positioned by start/end with runtime, status color (from PR3), and notional cost.
- Visually distinguish lifecycle/empty sessions (PR1) and highlight long-running or high-cost PRs (and low efficiency from PR8 when present).
- Show gaps, retries, and failed attempts; clicking a PR drills to its session then prompt (reuse existing PromptDetail navigation).
- Add `frontend/src/api.ts` functions `getRuns()` / `getRun(run_id)` with TS interfaces mirroring the PR2/PR3 responses.
- No backend change beyond what PR2/PR3 already expose; if a needed field is missing, add it additively to `GET /runs/{run_id}`.

## Gate / precondition for this PR
PR2 + PR3 green (run + outcome data on the API); pytest green; `frontend` builds.

## Acceptance â€” you must be able to demonstrate
- `cd frontend && npm run build` succeeds with the new route wired into the nav.
- With a seeded run, the timeline renders all PRs in order, empty sessions are visually distinct, and status colors match `GET /runs/{run_id}`.
- `gh issue close 13`; shows `CLOSED`.

## Handoff note from the plan
Run timeline is the home for efficiency (PR8) and redflag (PR12) surfacing.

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
       .orchestrator\outputs\pr11-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR12 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr11.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR12.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr11.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr11.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
