# PR9 â€” Advisor recommendation feed API

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor — Advisor Orchestration Run-Sequence**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR8) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: plan.md)

## Your scope (do ONLY this)
- One API returning the feed newest/most-severe first, deduped by `(session_id, type)` within a window,

## Gate / precondition for this PR
PR7 green (table exists); PR8 producing recommendations.

## Acceptance â€” you must be able to demonstrate
- Each item exposes severity + reason + evidence + suggested_action; acknowledging hides it; no

## Handoff note from the plan
The single actionable surface the frontend (PR18) renders.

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
