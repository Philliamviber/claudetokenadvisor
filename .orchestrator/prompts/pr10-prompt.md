# PR10 â€” Weekly + session burn forecast

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor — Advisor Orchestration Run-Sequence**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR9) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: plan.md)

## Your scope (do ONLY this)
- Project weekly usage at current pace; time-to-50/80/90/100%; reset-aware safe-to-continue advice (C1,

## Gate / precondition for this PR
PR2 green (correct windows) and PR7 green (feed).

## Acceptance â€” you must be able to demonstrate
- Projected weekly % + the four time-to-threshold values render; plain-English recommendation emitted.
- With caps unknown: absolute totals + reset countdown, no fake %.

## Handoff note from the plan
Forecasting feeds the budget warnings (PR12) and risk score (PR11).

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
       .orchestrator\outputs\pr10-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR11 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr10.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR11.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr10.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr10.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
