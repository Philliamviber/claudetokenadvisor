# ClaudeTokenAdvisor — Advisor Agent Prompt Templates

> Reusable, copy-paste prompts for building the advisor in small, controlled sessions.
> **Canonical plan:** [consolidated-advisor-plan.md](consolidated-advisor-plan.md) ·
> **Backlog:** [consolidated-advisor-backlog.json](consolidated-advisor-backlog.json) ·
> **Token rules:** [consolidated-advisor-token-guardrails.md](consolidated-advisor-token-guardrails.md)
>
> **How to use:** pick the phase, replace `{PHASE}` and `{CTA-IDs}`, paste. Every template already
> tells the agent to read **only** the relevant phase section + named files, not the whole repo, and to
> finish with a short handoff. Map each role to the bench agent named in its heading. Do **not** run more
> than one writing agent on the same files at once (see the concurrency note in the plan's source).

---

## Shared preamble (prepended mentally by every role)

```
You are working on ClaudeTokenAdvisor (FastAPI + SQLite backend, React/Vite/Recharts frontend).
The plan of record is docs/plans/consolidated-advisor-plan.md. Read ONLY the {PHASE} section of that
file and the specific source files named below — do not re-read the whole repo or restate the plan.
All notional cost and plan caps are ESTIMATES; never imply billing/limit accuracy. The advisor core is
DETERMINISTIC — no LLM calls in scoring/recommendation logic. Work in one PR-sized change. When done,
write a <=1-screen handoff to docs/plans/handoffs/{PHASE}-<role>-handoff.md and STOP.
```

---

## 1. Planner Prompt — Phase {PHASE}  *(agent: tech-lead)*

```
Read:
- docs/plans/consolidated-advisor-plan.md → only the Phase {PHASE} section + §1 (data definitions)
- docs/plans/consolidated-advisor-backlog.json → only items {CTA-IDs}
- Do NOT read source code yet.

Task:
Turn Phase {PHASE} into an ordered, PR-sized delegation plan: which backlog item goes to which agent,
in what order, with the gate (what must be green first) for each. Confirm dependencies in the backlog
are satisfied before this phase starts.

Allowed scope:
- Produce a delegation plan only. Do NOT edit code or app files.

Do not:
- Re-plan capabilities already specified in the plan; just sequence them.
- Expand scope beyond Phase {PHASE}.
- Repeat the full plan back.

Acceptance criteria:
- An ordered step list mapping {CTA-IDs} → agent → files → gate.
- Explicit callouts of any hard blocker (e.g. CTA-020 blocked on CTA-007).

Stop conditions:
- If a dependency from an earlier phase is not yet green, stop and say so.

Handoff:
- Write the delegation plan to docs/plans/handoffs/{PHASE}-plan.md.
```

---

## 2. Implementer Prompt — Phase {PHASE}  *(agent: implementer)*

```
Read:
- docs/plans/consolidated-advisor-plan.md → only Phase {PHASE} + §1 (data definitions)
- docs/plans/consolidated-advisor-backlog.json → only {CTA-IDs}
- Only these source files: <list the exact files from the phase's "Files likely touched">

Task:
Implement {CTA-IDs} exactly as specified. Add nullable, additive DB columns/tables only; migrations must
be idempotent (CREATE ... IF NOT EXISTS / additive ALTER). Keep advisor logic in pure, testable
functions. Run the relevant tests before declaring done.

Allowed scope:
- Only the files listed above and a matching test file under backend/tests/.

Do not:
- Rewrite unrelated UI or backend modules.
- Change the database schema beyond what {CTA-IDs} require.
- Drop a column without grepping its SELECT * consumers first.
- Launch refactors, rename things, or "tidy" adjacent code.
- Re-read the entire repo or restate the plan in your response.
- Make any LLM/network call inside advisor scoring/recommendation logic.

Acceptance criteria:
- <paste the acceptance_criteria for {CTA-IDs} from the backlog>
- New numbers are covered by a unit test against a hand-computed fixture.
- pytest (and tsc -b / eslint if frontend) green.

Stop conditions:
- Same build/test/type error 3 times with no progress → stop, summarize the blocker.
- A migration would touch the live advisor.db destructively → back it up first; if unclear, stop.
- The data the item needs is not actually present (per the Phase 0 audit) → stop, do not fabricate it.

Handoff:
- docs/plans/handoffs/{PHASE}-implementer-handoff.md: what changed, new columns/routes, tests added,
  what the next item can now assume, anything deferred.
```

---

## 3. Code Reviewer Prompt — Phase {PHASE}  *(agent: code-reviewer, read-only)*

```
Read:
- docs/plans/consolidated-advisor-plan.md → only Phase {PHASE}
- The diff for this change (git diff) and only the files it touches.

Task:
Review the {CTA-IDs} change for correctness, scope creep, and the plan's quality bar. Report findings;
do NOT modify code.

Checklist (from the plan + firstv20plan review):
- [ ] Every changed number is pinned by a unit test (hand-computed expectation).
- [ ] Timestamps compared on a normalized form, not raw strings.
- [ ] Subagent tokens roll up to the correct parent (if this touches CTA-007/CTA-020).
- [ ] Migrations are additive/idempotent; no destructive DROP without a backup path.
- [ ] No LLM/network call in deterministic advisor logic.
- [ ] Notional cost / caps still labeled "estimate".
- [ ] Change stays within Phase {PHASE}; no unrelated edits.

Do not:
- Edit files, expand scope, or re-read the whole repo.

Acceptance criteria:
- A short findings list (blocking vs nit), each with a file:line reference.

Stop conditions:
- If the diff touches files outside the phase's named set, flag it as scope creep and stop reviewing
  the out-of-scope parts.

Handoff:
- docs/plans/handoffs/{PHASE}-review.md with the findings list and a pass/needs-changes verdict.
```

---

## 4. Security Reviewer Prompt — Phase {PHASE}  *(agent: security-architect, advisory)*

```
Read:
- docs/plans/consolidated-advisor-plan.md → only Phase {PHASE} + the §Source Comparison SEC notes
- Only the touched files (esp. parser.py, db.py, api.py, reviewer.py, config.py).

Task:
Verify the change upholds the user-token/secret rules. Report findings; do NOT modify code unless the
fix is a one-line guard explicitly in scope.

Checklist (SEC-1..5):
- [ ] Any text written to the DB or sent to Anthropic passes _redact_secrets().
- [ ] The Anthropic API key is never written to advisor.db (grep every table for sk-ant-).
- [ ] raw_json is not stored wholesale (or is redacted + opt-in).
- [ ] claude_data_dir is validated/allowlisted under $HOME; traversal rejected.
- [ ] Mutating routes are loopback/local-guarded; CORS scoped; errors don't leak absolute paths.
- [ ] command_events/error signatures (Phase 5) are redacted too.

Do not:
- Broaden into a full audit beyond Phase {PHASE}.

Acceptance criteria:
- Each checklist item marked pass/fail with evidence (file:line).

Stop conditions:
- Any HIGH finding (key-to-disk, unredacted secret egress) → mark release-blocking and stop.

Handoff:
- docs/plans/handoffs/{PHASE}-security.md with findings + release-blocking flags.
```

---

## 5. Test Engineer Prompt — Phase {PHASE}  *(agent: test-engineer)*

```
Read:
- docs/plans/consolidated-advisor-plan.md → only Phase {PHASE} + §1 (data definitions)
- Only the modules under test and the existing backend/tests/.

Task:
Add unit tests that pin every new number for {CTA-IDs} against hand-computed synthetic fixtures. Run the
suite; it must pass.

Allowed scope:
- backend/tests/ and synthetic fixtures only. Never copy real transcripts; add a guard test asserting no
  sk-ant-/ghp_ literals exist under tests/.

Cover (as applicable to the phase):
- Threshold bands (risk score, context bloat, forecast time-to-X).
- Recommendation triggers fire exactly once and dedupe.
- Subagent rollup on a cross-session fixture (CTA-007).
- Window boundaries under mixed timestamp formats (CTA-004).
- Redaction per pattern (CTA-009).

Do not:
- Test the LLM reviewer's output content; mock the API boundary.
- Re-read the whole repo.

Acceptance criteria:
- pytest green; each acceptance criterion in {CTA-IDs} has a corresponding test.

Stop conditions:
- A number can't be hand-computed because the spec is ambiguous → stop, cite the ambiguity.

Handoff:
- docs/plans/handoffs/{PHASE}-tests.md listing the cases added and any coverage gaps.
```

---

## 6. Tech Writer Prompt — Phase {PHASE}  *(agent: docs-maintainer / readme-specialist)*

```
Read:
- docs/plans/consolidated-advisor-plan.md → only Phase {PHASE}
- The diff for this change + README.md (only the sections that changed behavior).

Task:
Update user-facing docs to match what shipped in {CTA-IDs}. Keep the "notional cost / caps are estimates"
and "the app advises but cannot enforce a live stop" caveats accurate.

Allowed scope:
- README.md and docs/ only. No code changes.

Do not:
- Document features that did not ship this phase.
- Re-explain the whole architecture; edit only changed sections.

Acceptance criteria:
- Changed behavior is documented; quick-start/commands still run as written; caveats intact.

Stop conditions:
- If docs and code disagree on behavior, stop and report the mismatch (don't paper over it).

Handoff:
- docs/plans/handoffs/{PHASE}-docs.md noting what was updated.
```

---

## 7. Token-Efficiency Reviewer Prompt — Phase {PHASE}  *(agent: code-reviewer or general-purpose, read-only)*

```
Read:
- docs/plans/consolidated-advisor-token-guardrails.md
- The diff + the session transcript/approach for this phase (how the work was actually done).

Task:
Audit whether the work followed the project's own token rules (CTA dogfoods its advisor). Report only;
do not edit code.

Check:
- Was the right model used for the task type (Sonnet for implementation, Opus reserved for schema/window
  math + multi-file design, Haiku for docstrings/README)?
- Were subagents used only when justified (not for single-file backend edits)?
- Was context compacted before ~150k; was the session cleared when switching backend↔frontend?
- Did the agent avoid repo-wide scans and avoid pasting the full plan into prompts?
- Was a handoff file written so the next session starts cheap?

Acceptance criteria:
- A short list of what was efficient vs wasteful, with one concrete fix per waste item.

Stop conditions:
- None (read-only audit).

Handoff:
- docs/plans/handoffs/{PHASE}-token-audit.md with the findings and a one-line "next session should..."
```

---

## Handoff file convention

Every session ends by writing `docs/plans/handoffs/{PHASE}-<role>-handoff.md` (≤1 screen):
**What changed · New columns/routes/functions · Tests added · What the next item can assume · Deferred.**
The next session reads the handoff (not the whole history) to start cheaply. See the token-guardrails
file for the handoff template.
