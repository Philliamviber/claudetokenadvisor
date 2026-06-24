# PR2 â€” Timestamp + append + upsert hardening

You are implementing exactly ONE pull request scope for the project
**ClaudeTokenAdvisor — Advisor Orchestration Run-Sequence**. This is a FRESH session: you have no memory of prior PRs. Treat
the current repo working tree (already at the branch left by PR1) as your
starting ground truth. Read only what you need â€” do not re-derive the whole
design. Token efficiency is a hard requirement.

(Source plan: plan.md)

## Your scope (do ONLY this)
- Normalize timestamps to a canonical UTC form at parse time; sort/compare on that (BUG-5, CTA-004).
- Advance the append offset only past newline-terminated lines; never lose a completed line behind a

## Gate / precondition for this PR
PR0 green.

## Acceptance â€” you must be able to demonstrate
- Mixed `Z`/`+00:00` + varying fractional digits sort correctly; window-boundary test passes.
- Append a partial then a completed line, re-ingest → no event lost.

## Handoff note from the plan
Correct ordering underpins windows, forecasting, and the context series; `parser.py`/`sessions.py`/`db.py` hardened.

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
