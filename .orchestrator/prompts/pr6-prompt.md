# PR6 â€” Secret redaction + data minimization

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor — Advisor Orchestration Run-Sequence**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR5) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: plan.md)

## Your scope (do ONLY this)
- One `_redact_secrets()` used by both DB storage and the review-send path; patterns `sk-ant-`, `ghp_`,
- Stop storing `raw_json` wholesale (grep `SELECT *` consumers first); add a purge route to wipe stored

## Gate / precondition for this PR
PR0 green; (independent of PR3/PR4, can run in parallel on disjoint files).

## Acceptance â€” you must be able to demonstrate
- Each secret pattern masked with a test; non-secret text unchanged; reviewer path uses redacted form.
- A grep test asserts no `sk-ant-` literal in any DB table (also guards SEC-3, the API key).

## Handoff note from the plan
Release-blocking security baseline; PR16 reuses `_redact_secrets()` on commands/errors.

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
       .orchestrator\outputs\pr6-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR7 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr6.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR7.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr6.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr6.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
