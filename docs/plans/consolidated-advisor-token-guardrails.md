# ClaudeTokenAdvisor — Token Guardrails for Build Sessions

> Rules for the Claude Code sessions that **build** the advisor. CTA dogfoods its own advice: the
> thresholds the app recommends to users are the thresholds its builders follow. Keep this short — link
> to it from prompts instead of restating it.
>
> Canonical plan: [consolidated-advisor-plan.md](consolidated-advisor-plan.md). These rules implement
> §7 (Token-efficient execution) of that plan.

---

## Model selection (per task type)

| Task | Model | Why |
|---|---|---|
| Parser/db/api implementation from a clear backlog item | **Sonnet** | Default; strong code, cheaper than Opus |
| 5-hour-window math, forecast/risk scoring formulas, schema migration design, multi-file synthesis | **Opus** | Correctness-critical + cross-file reasoning; worth the premium |
| Docstrings, README/doc edits, CSV column labels, comment passes | **Haiku** | Cheapest; the task is mechanical |
| Planning / delegation / phase sequencing | **Opus** (tech-lead) | One-time, high-leverage |
| Reviewing a single diff | **Sonnet** | Sufficient for scoped review |

Rule of thumb (the same one the app will flag): **if it's implementation-heavy and not making an
architecture decision, use Sonnet, not Opus.** Reserve Opus for the window-boundary algorithm, the
subagent-attribution fix (CTA-007), and any schema migration on the 117 MB live DB.

---

## Subagents — when and when not

**Use a subagent when:**
- A phase has a genuinely separable, read-only sweep (e.g. the Phase 0 data-availability spike →
  Explore/general-purpose).
- A distinct role adds real value on a finished change (code-reviewer, security-architect, test-engineer
  on a diff).

**Do NOT use a subagent when:**
- The change is a single backend file from a clear backlog item — just edit it (an implementer subagent
  here only multiplies tokens; this is exactly the `subagent_multiplier ≥ 3` waste the app warns about).
- You'd be spawning more than ~2–3 agents for one PR-sized unit. Fan-out ≥ 6 on a focused task is the
  app's own "split into staged tasks" signal — heed it.
- Overnight/unattended runs: disable `general-purpose` and any agent whose output you won't review
  before the next step. Keep the bench minimal (implementer + test).

---

## Compact / clear / split (same rules the app recommends)

- **Compact** when session context approaches **~150k tokens** and the task is still active. Don't carry
  a 180k context into "just one more file."
- **Clear** (start a fresh session, after writing a handoff) when you switch workstream — e.g. moving
  from **backend correctness (Phase 1)** to **frontend charts (Phase 6)**, or from one repo to another.
  Topic/branch/repo change under high context = clear.
- **Split** a task that spans ≥3 of {implementation, tests, docs, security review, release} into
  separate sessions. One PR-sized unit per session is the whole point of the `## PR<N>` orchestration.
- **Pause for human review** if the same build/test/type error appears **3 times** with no file change,
  or if cost since the last meaningful change exceeds your soft cap — don't loop.

---

## Stopping automation safely (overnight / AutomationOrchestrator runs)

Apply these as stop conditions on any unattended run (they mirror the app's budget guardrails):
- Stop if a single PR session exceeds its notional soft cap (suggested **$8**).
- Stop if context exceeds **150k** and no compact happened.
- Stop if the same error repeats **3** times.
- Stop if there are **no file changes after ~$2** of usage.
- Stop if the weekly usage estimate exceeds **~70%** — don't start a subagent-heavy overnight job near a
  cap; wait for reset.
- Each `## PR<N>` runs as a **fresh** session gated on a GREEN flag, so a stuck PR can't bleed context
  into the next one. Keep it that way.

---

## Handoff files (how to avoid re-deriving context)

After every PR-sized change, write `docs/plans/handoffs/<pr-or-phase>-<role>-handoff.md`, ≤1 screen:

```markdown
# Handoff — <PR/CTA-id> <role>
What changed: <files + one line each>
New schema/routes/functions: <names only>
Tests added: <file + what they pin>
Next item can assume: <the contract the next session relies on>
Deferred / gotchas: <anything intentionally not done>
```

The next session reads the **handoff + the phase section**, not this whole conversation. That is how the
build stays cheap.

---

## Don't waste tokens re-stating the plan

- Link to a phase section and backlog IDs (`consolidated-advisor-plan.md §Phase 3` + `CTA-015..019`).
  Do not paste the plan into a prompt.
- Don't re-read the whole repo. Open only the files named in the phase's "Files likely touched" plus
  `git diff`.
- Don't restate requirements back in your response; act on them and report only what changed.
- Keep prompts verbose enough to prevent mistakes (scope, files, acceptance, stop conditions) but no
  more — the agent-prompts file is the calibrated length.

---

## Quick reference (the numbers, in one place)

| Signal | Threshold | Action |
|---|---|---|
| Context size | 150k / 180k | compact / clear-or-split |
| Subagent multiplier | ≥ 3 | reduce agents |
| Subagent fan-out | ≥ 6 | split into staged tasks |
| Repeated error | ≥ 3 | pause, human review |
| Cost since last file change | ≥ $2 (≥20 events) | summarize blocker, pause |
| Per-PR session soft cap | ~$8 | stop the run |
| Weekly usage estimate | ~70% / 80% / 95% | caution / warning / stop non-essential automation |

These are estimates and starting defaults — tune them in the app's Settings/budget rules. They are
advisory; the app (and these rules) cannot forcibly stop a live run, so wire the hard stops into your
automation config.
