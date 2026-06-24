# PR1 â€” Data-availability audit spike (read-only)

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor — Advisor Orchestration Run-Sequence**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR0) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: plan.md)

## Your scope (do ONLY this)
- Against real `~/.claude/projects`, verify and document (CTA-003): do sidechain events carry a parent
- Write findings to `docs/plans/handoffs/phase0-data-audit.md`. No app-code edits.

## Gate / precondition for this PR
PR0 green (test harness exists).

## Acceptance â€” you must be able to demonstrate
- The audit doc states, with cited line shapes, the exact derivation path or blocker for each
- Subagent linkage on disk is explicitly confirmed or flagged (drives the PR4 design).

## Handoff note from the plan
PR4 (subagent fix) and PR16 (parser expansion) consume this audit; if linkage is absent, surface it.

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
       .orchestrator\outputs\pr1-report.md
   Include: files + commits with SHAs, how each Acceptance item was satisfied,
   any deviations, and anything PR2 must know.

2. EXACTLY ONE lightweight handoff flag:
   - On success + safe to continue:
         .orchestrator\flags\greenflagpr1.md
     whose FIRST line is exactly:
         STATUS: GREEN
     then <=8 lines: post-PR branch/SHA and a one-line handoff for PR2.
   - On a CRITICAL blockage / unmet acceptance / failed precondition:
         .orchestrator\flags\redflagpr1.md
     whose FIRST line is exactly:
         STATUS: RED
     then: the blocking finding, why it's critical, and the human decision
     needed before the chain resumes.

Write ONLY ONE flag file. A valid greenflagpr1.md with STATUS: GREEN
is the sole signal that the chain may proceed. Absence is treated as a halt.
