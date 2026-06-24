# ClaudeTokenAdvisor — Advisor Orchestration Run-Sequence

> Machine-readable run sequence for **AutomationOrchestrator** (`Build-AutomationRepo`). This file is at
> the tool's DEFAULT `-PlanPath` (`docs/plan.md`), so `Build-AutomationRepo`/`Get-AutomationPlan` pick it
> up with no `-PlanPath` argument. The human design rationale, data definitions, capabilities, and
> acceptance detail live in [plans/consolidated-advisor-plan.md](plans/consolidated-advisor-plan.md) —
> read **that** for context, **this** for the order of work. Backlog IDs (`CTA-NNN`) map to
> [plans/consolidated-advisor-backlog.json](plans/consolidated-advisor-backlog.json).
>
> Each `## PR<N>` below becomes one fresh, isolated `claude -p` session with the repo as CWD, gated on a
> GREEN flag (the prior PR's acceptance being met).
>
> ```powershell
> # validate first (expect 20 PRs, zero warnings):
> Get-AutomationPlan  -Repo C:\Data\repo\claudetokenadvisor
> # then run (default -PlanPath is this file, docs/plan.md):
> Build-AutomationRepo -Repo C:\Data\repo\claudetokenadvisor
> ```
>
> Stack (already built, v0.1): Python + FastAPI + SQLite backend; React + Vite + Recharts frontend.
> Data source: local Claude Code JSONL transcripts under `~/.claude/projects/`. All advisor scoring is
> deterministic (no LLM calls). All notional cost / caps are estimates.

## PR0 — Test harness + CI safety net

### Scope
- Create `backend/tests/` (pytest) with synthetic JSONL fixtures; author `test_parser.py`,
  `test_pricing.py`, `test_sessions.py` pinning current parser/cost/window behavior (CTA-001).
- Add `.github/workflows/ci.yml` running `pytest` (backend) + `tsc -b`/`eslint` (frontend) on PRs,
  seeded with a small synthetic fixture dir — never the real `advisor.db` (CTA-002).
- See plans/consolidated-advisor-plan.md §Phase 0 for rationale.

### Gate
Clean working tree on a feature branch (e.g. `advisor-v2`); existing app runs.

### Acceptance
- `python -m pytest backend/tests -q` passes against synthetic fixtures.
- Each model's per-turn cost is asserted against a hand-computed value.
- CI runs pytest + frontend typecheck/lint on PRs; no real transcript or secret literal under `tests/`.

### Handoff
Green suite is the regression gate for every later PR; fixtures live under `backend/tests/`.

## PR1 — Data-availability audit spike (read-only)

### Scope
- Against real `~/.claude/projects`, verify and document (CTA-003): do sidechain events carry a parent
  link (`parentUuid`/parent `sessionId`)? Is `context_tokens_estimate` derivable per the locked formula?
  Are `tool_use`/`tool_result` blocks present and parseable for commands/errors/file-changes?
- Write findings to `docs/plans/handoffs/phase0-data-audit.md`. No app-code edits.

### Gate
PR0 green (test harness exists).

### Acceptance
- The audit doc states, with cited line shapes, the exact derivation path or blocker for each
  Phase-1/Phase-5 input.
- Subagent linkage on disk is explicitly confirmed or flagged (drives the PR4 design).

### Handoff
PR4 (subagent fix) and PR16 (parser expansion) consume this audit; if linkage is absent, surface it.

## PR2 — Timestamp + append + upsert hardening

### Scope
- Normalize timestamps to a canonical UTC form at parse time; sort/compare on that (BUG-5, CTA-004).
- Advance the append offset only past newline-terminated lines; never lose a completed line behind a
  partial one (BUG-4). Make upsert update all derived columns on re-parse or document the append-only
  contract + add a force-reparse path (BUG-3) (CTA-005).

### Gate
PR0 green.

### Acceptance
- Mixed `Z`/`+00:00` + varying fractional digits sort correctly; window-boundary test passes.
- Append a partial then a completed line, re-ingest → no event lost.

### Handoff
Correct ordering underpins windows, forecasting, and the context series; `parser.py`/`sessions.py`/`db.py` hardened.

## PR3 — Incremental rebuild + ingest lock

### Scope
- Make rebuild incremental (only sessions/windows touched by new events) or move it off the request
  path; keep a full-rebuild admin route (BUG-1). Add a process-level ingest lock returning 409 when busy
  (BUG-6) (CTA-006).

### Gate
PR2 green.

### Acceptance
- A full-vs-incremental reconciliation test passes.
- Concurrent ingest returns 409, not corruption or `database is locked`.

### Handoff
Refresh stays fast as history grows; safe under concurrent sessions.

## PR4 — Subagent token attribution fix (BUG-2)

### Scope
- Using the PR1 audit's confirmed linkage, stitch subagent (`agent-*.jsonl`) turns into their parent
  prompt so subagent tokens roll up correctly across separate files (CTA-007). Add `has_subagents` /
  `subagent_fanout` to prompts.

### Gate
PR1 audit complete (linkage known) and PR2 green.

### Acceptance
- Cross-session fixture: subagent tokens attributed to the correct parent prompt.
- Parent prompt total = sum of its turns including rolled-up subagents.

### Handoff
Unblocks all agent analytics (PR14/PR15); subagent token cost is now trustworthy.

## PR5 — Derive repo_name + context_tokens_estimate

### Scope
- Additive nullable columns on `events`: `repo_name` (last segment of `cwd`) and
  `context_tokens_estimate` (`input + cache_read + cache_creation` input tokens per turn). Populate on
  ingest (CTA-008). Idempotent migration.

### Gate
PR2 green (timestamps normalized).

### Acceptance
- Columns populate on re-ingest; context estimate matches the locked formula on a fixture.
- Migration is additive/idempotent; backup taken before touching the live DB.

### Handoff
Enables cost-by-repo (PR13) and the context bloat tracker (PR8) with no new extraction.

## PR6 — Secret redaction + data minimization

### Scope
- One `_redact_secrets()` used by both DB storage and the review-send path; patterns `sk-ant-`, `ghp_`,
  `Bearer`, `password=`, `api_key=`, AWS keys, JWTs (SEC-1/4, CTA-009).
- Stop storing `raw_json` wholesale (grep `SELECT *` consumers first); add a purge route to wipe stored
  text while keeping metrics (SEC-1, CTA-010).

### Gate
PR0 green; (independent of PR3/PR4, can run in parallel on disjoint files).

### Acceptance
- Each secret pattern masked with a test; non-secret text unchanged; reviewer path uses redacted form.
- A grep test asserts no `sk-ant-` literal in any DB table (also guards SEC-3, the API key).

### Handoff
Release-blocking security baseline; PR16 reuses `_redact_secrets()` on commands/errors.

## PR7 — Recommendations table + advisor rules engine core

### Scope
- Add `backend/advisor.py` (deterministic, pure-function rules) and a `recommendations` table. Each rule
  returns `{severity, type, message, reason, evidence, suggested_action, estimated_benefit}` (CTA-011).
- No LLM/network calls in this module. Keep distinct from `reviews`/AI `prompt_score`.

### Gate
PR5 green (context estimate available).

### Acceptance
- Rules are pure, unit-tested functions; recommendations persist to the table.
- The module makes zero network calls (asserted).

### Handoff
The structural heart of the advisor; PR8–PR17 emit into it.

## PR8 — Context bloat tracker + compact/clear/split engine

### Scope
- Context-size-over-time per session with banded notes at 50k/100k/150k/180k + cost-growth ratio (C3,
  CTA-012). Deterministic verdict per session: Continue / Compact / Clear / Split / Stop (C4, CTA-013).

### Gate
PR7 green.

### Acceptance
- Series renders per session; threshold notes at the right bands.
- compact ≥150k-active; clear on repo/branch/topic change under high context; split on ≥3 task types —
  each pinned by a unit test and emitted to the feed.

### Handoff
First user-visible "active advisor" behavior; pause-on-3-errors rule activates later in PR17.

## PR9 — Advisor recommendation feed API

### Scope
- One API returning the feed newest/most-severe first, deduped by `(session_id, type)` within a window,
  with acknowledge/expire lifecycle (C12, CTA-014).

### Gate
PR7 green (table exists); PR8 producing recommendations.

### Acceptance
- Each item exposes severity + reason + evidence + suggested_action; acknowledging hides it; no
  duplicate spam.

### Handoff
The single actionable surface the frontend (PR18) renders.

## PR10 — Weekly + session burn forecast

### Scope
- Project weekly usage at current pace; time-to-50/80/90/100%; reset-aware safe-to-continue advice (C1,
  CTA-015). Deterministic. Degrade gracefully when caps unknown.

### Gate
PR2 green (correct windows) and PR7 green (feed).

### Acceptance
- Projected weekly % + the four time-to-threshold values render; plain-English recommendation emitted.
- With caps unknown: absolute totals + reset countdown, no fake %.

### Handoff
Forecasting feeds the budget warnings (PR12) and risk score (PR11).

## PR11 — Session risk score (available factors)

### Scope
- 0–100 weighted score + Low/Med/High/Critical using context (30), subagent fan-out (25), weekly usage
  (10); error (20) and cost-since-change (15) factors deferred to PR17 (C2, CTA-016). Note "partial
  signals" until then. Distinct from AI `prompt_score`.

### Gate
PR4 green (fan-out trustworthy) and PR7 green.

### Acceptance
- Each threshold band pinned by tests; label + top factors + recommendation render.

### Handoff
Risk label drives feed actions; completed in PR17.

## PR12 — Budget rules + per-scope soft caps

### Scope
- `budget_rules` table (session/repo-daily/repo-weekly/automation-run); emit advice (not enforcement)
  when crossed, including the matching stop-condition text (C11, CTA-017). User-editable.

### Gate
PR5 green (repo attribution) and PR9 green (feed).

### Acceptance
- Rules user-editable; status computes against current spend; exactly one deduped feed item per crossing.
- UI/text states the app advises but cannot enforce a live stop.

### Handoff
Budget status ties into cost-by-repo/branch (PR13).

## PR13 — Task classifier + cost by repo/branch/task

### Scope
- Deterministic task-type classifier (branch prefix + prompt keywords + agent type), user-overridable
  (CTA-018). Ranked cost tables + trend for repo/branch/task as GROUP BY queries/views, not new tables
  (C7, CTA-019).

### Gate
PR5 green (repo/branch) ; classifier before the cost-by-task view.

### Acceptance
- Classifier matches a labeled fixture set within tolerance; user override persists and wins.
- Top repos/branches by cost render and sort; task breakdown appears after the classifier; totals
  reconcile with prompt sums.

### Handoff
Feeds model-recommendation history (PR15) and charts (PR18).

## PR14 — Subagent multiplier + fan-out

### Scope
- Multiplier = total / parent-only; fan-out count; per-subagent cost bars; fan-out tree when linkage
  supports it (C5, CTA-020). Warnings at multiplier ≥3 and fan-out ≥6.

### Gate
PR4 green and verified (subagent attribution correct) — hard block; do not start otherwise.

### Acceptance
- Multiplier matches a hand-computed fixture; tree renders parent→children; warnings fire at thresholds.

### Handoff
Typed agent labels arrive with PR16; cost-side ROI in PR15.

## PR15 — Agent ROI cost-ranking + model recommendation history

### Scope
- Per-agent cost/tokens/sessions ranking; ROI/output column deferred to PR17 (C6 cost side, CTA-021).
- Recommended-vs-actual model by task type, mismatch flag, conservative advice (C9, CTA-022).

### Gate
PR4 green (agent cost) and PR13 green (task_type).

### Acceptance
- Agents ranked by cost (ROI column shows "cost only — output not yet measured").
- Per-task recommended/actual table + an aggregate; advisory only.

### Handoff
ROI completes in PR17 once artifacts exist.

## PR16 — Parser expansion: tool_use / tool_result extraction

### Scope
- Extend the parser to read `tool_use` (Bash command, Edit/Write paths, `Task` `subagent_type`) and
  `tool_result` (error text → normalized signature). Populate `command_events`, `artifacts`, and typed
  `agent_name` (CTA-023). Run `_redact_secrets()` on commands/errors.

### Gate
PR1 audit confirms blocks are parseable; PR6 green (redaction available).

### Acceptance
- `command_events` + `artifacts` populate from a fixture; `agent_name` resolved from `Task`
  `subagent_type`; error text normalized to a stable signature.

### Handoff
Unlocks runaway detection, cost-per-artifact, typed ROI, and full risk scoring (PR17).

## PR17 — Runaway detection + cost-per-artifact + risk/ROI backfill

### Scope
- Runaway/wasted-loop detection with evidence + stop rec (C8, CTA-024). Cost per file-changed and per
  failed loop (C10, CTA-025). Backfill risk-score error/cost factors (CTA-026) and agent ROI output side
  (CTA-027).

### Gate
PR16 green (extraction available).

### Acceptance
- error ≥3 AND no file change → critical stop; cost-since-change ≥$2 AND events ≥20 → warning; evidence
  cites the real repeated command/error.
- Cost-per-file-changed computes; risk score gains all five factors (drop "partial signals"); agent ROI
  column lights up.

### Handoff
Advisor feature-complete for the deterministic core; remaining work is presentation.

## PR18 — Advisor UI cards + feed view + charts

### Scope
- Frontend: recommendation feed view (severity/reason/evidence/action + acknowledge) and advisor cards
  (CTA-028); the chart set from plan §3 over already-tested aggregates (CTA-029). View layer only.

### Gate
PR9 green (feed API) and the relevant aggregate endpoints (PR10/PR13/PR14) green.

### Acceptance
- Feed view shows all required fields + acknowledge; every chart reads a tested aggregate; MVP chart
  variants first.

### Handoff
The advisor is usable end to end; exports/docs follow.

## PR19 — CSV export + docs refresh + badges

### Scope
- Extend CSV export with advisor scopes (cost-by-repo/branch/task, recommendations, risk history)
  (CTA-030). README/docs refresh for the advisor with estimate/limit caveats; land the unknown-model
  amber badge and hide-prompt-text toggle if not already shipped (CTA-031).

### Gate
PR13 green (aggregates) and PR18 green (UI).

### Acceptance
- New export scopes return valid CSV; existing scopes unchanged.
- README documents the advisor + caveats; unknown-model rows show an amber badge; hide-text toggle
  defaults to shown.

### Handoff
Final PR — advisor documented, exportable, and shippable as v2.0.
