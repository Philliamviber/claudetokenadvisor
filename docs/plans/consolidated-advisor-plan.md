# ClaudeTokenAdvisor — Consolidated Advisor Plan

> **Status:** PLANNING — canonical source of truth for the "passive dashboard → active advisor" evolution.
> **Repo:** `C:\Data\repo\claudetokenadvisor`. **Last updated:** 2026-06-24.
> **Reads as standalone.** A fresh Claude Code session should be able to implement any one phase from
> this file + the named source files alone, without this conversation's history.
>
> **Companion files (do not duplicate their content here):**
> - Machine backlog → [consolidated-advisor-backlog.json](consolidated-advisor-backlog.json)
> - Per-role agent prompts → [consolidated-advisor-agent-prompts.md](consolidated-advisor-agent-prompts.md)
> - Build-time token rules → [consolidated-advisor-token-guardrails.md](consolidated-advisor-token-guardrails.md)
> - AutomationOrchestrator run-sequence (`## PR<N>`) → [consolidated-advisor-plan.orchestration.md](consolidated-advisor-plan.orchestration.md)
> - A verbatim copy of this file also lives at `docs/plan.md`.

---

## 0. The one-paragraph thesis

ClaudeTokenAdvisor (CTA) already ships a working **passive dashboard** (v0.1): it parses Claude Code
JSONL transcripts into windows / sessions / prompts and shows tokens, notional cost, and an on-demand
AI prompt score. The two source plans point the same direction — make it an **advisor that recommends
an action** (continue / compact / clear / split / switch model / reduce subagents / stop automation) —
but they disagree on *order*. The trends export front-loads features that depend on data the current
core either **computes wrongly** (subagent token rollup, BUG-2) or **does not extract at all** (context
size, commands, errors, file changes). This plan resolves that: **harden and extend the data
foundation first, layer deterministic advice on top, and defer anything that needs new transcript
extraction until the parser can supply it.** Deterministic rules before LLM advice; local-first before
ML; every number pinned by a test before any UI consumes it.

---

## Source Comparison

Two sources were merged (plus two context docs they each reference):

- **Original agent-reviewed plan** = [`firstv20plan.md`](../firstv20plan.md) (Opus architecture review, 2026-06-23),
  standing on [`oldPLAN10.md`](../oldPLAN10.md) (the v1.0 build plan: confirmed JSONL schema, pricing,
  SQLite tables, API routes) and the 12-item backlog [`whatcomesnext.md`](../../whatcomesnext.md).
- **New trends/statistics export** = [`claude_token_advisor_trends_export.md`](../claude_token_advisor_trends_export.md)
  (machine-readable advisor feature spec: capabilities, decision rules, scoring models, charts, phases).

### Original Plan Strengths
- **Verified ground truth.** Confirmed JSONL schema and `message.usage` shape, the canonical per-turn
  cost formula, and the existing `events / prompts / windows / reviews / settings` tables.
- **Correctness rigor.** Nine concrete bugs (BUG-1…9). The load-bearing one for the advisor is
  **BUG-2: subagent token rollup likely undercounts across separate `agent-*.jsonl` files** — the exact
  metric the trends export wants to chart. Also BUG-5 (timestamp string-sort breaks window boundaries,
  which forecasting depends on) and BUG-1/6 (full O(history) rebuild + no ingest lock).
- **Security rigor.** SEC-1 (DB stores unredacted transcripts incl. pasted secrets), SEC-2 (unauth
  localhost daemon + arbitrary `claude_data_dir`), SEC-3 (never persist the API key to the DB).
- **Process assets** ready to reuse: test strategy, code-review checklist, risk register, and the
  realistic 3-layer plan-caps strategy (transcripts contain **no** plan limits).

### New Trends Plan Strengths
- **Product clarity.** "Every metric must answer: keep going, compact, clear, split, switch model,
  reduce agents, or stop automation." This is the missing product spine for the existing dashboard.
- **Concrete thresholds & rules.** Context 50k/100k/150k/180k; subagent multiplier ≥3; fan-out ≥6;
  repeated error ≥3; cost-since-last-change ≥$2; projected-weekly ≥80/≥95. Deterministic and testable.
- **Scoring models.** Weighted `session_risk_score` (0–100) and `agent_efficiency_score`.
- **A centralized `Recommendation` entity + recommendation feed** — the structural piece that turns
  scattered metrics into one actionable surface.
- **Honest cost stance** that matches the original: notional cost is an estimate; never treat local
  telemetry as authoritative for account limits.

### Overlap / Duplicate Ideas (merged, not repeated)
| Idea in both | Resolution |
|---|---|
| Notional cost is an estimate; 5h-window/weekly is the real lens | Single statement; keep the "estimate" disclaimer in UI |
| Subagent rollup matters | **One** workstream: fix BUG-2 (Phase 1) *then* chart it (Phase 4) |
| Cost by repo / branch | One capability (§Capabilities #7) |
| A "Claude implementation prompt" | Replaced by the per-role templates in the agent-prompts file |
| Secret redaction (whatcomesnext #9 / SEC-1 vs trends "estimate" guardrail) | One `_redact_secrets()`, release-blocking, Phase 1 |
| Two "phase" lists | Collapsed into the single Phase 0–6 roadmap below |
| Trends data model (Session/Event/Artifact/BudgetRule/Recommendation) vs existing tables | **Extend** existing tables + add new ones — never greenfield a parallel schema |

### Conflicts or Ambiguities (resolved)
1. **Sequencing (the big one).** Trends marks `subagent_multiplier`, `cost_by_repo/branch`,
   `weekly_burn_forecast` as P0/Phase-1; the agent-reviewed plan says the core is unverified/buggy.
   **Resolution:** Phase 0–1 harden + extend the foundation before any advisor feature consumes it.
2. **Subagent data trust.** The multiplier chart assumes accurate per-agent attribution; BUG-2 says it
   is wrong. **Resolution:** the multiplier (Phase 4) is *blocked on* the BUG-2 fix (Phase 1) and a
   cross-file rollup test.
3. **Two "scores."** Trends `session_risk_score` (cost/safety) vs the existing AI prompt score 1–10
   (prompt quality). **Resolution:** keep both, name them distinctly (`risk_score` vs `prompt_score`);
   never blend.
4. **Schema shape.** **Resolution:** additive `ALTER TABLE` on `events`/`prompts` + new
   `recommendations`, `budget_rules`, `artifacts`, `command_events` tables. Idempotent migrations.
5. **False precision.** Trends shows exact dollars ($41.25). **Resolution:** keep them as illustrative
   examples only; round in UI and always label "notional / estimate."
6. **"Budgets" imply enforcement.** The app **cannot stop** a live Claude Code run. **Resolution:**
   the app *advises*; actual stop conditions are settings the user applies (see the guardrails file).

### Missing Pieces (in neither source — added here)
- **A data-availability ladder** (below). The single most important addition: it maps every advisor
  input to whether the data exists today, is cheaply derivable, needs parser expansion, or is out of
  scope — and that ladder *is* the phase ordering.
- **Event-level extraction is a prerequisite, not a feature.** Commands, errors, and file-changes
  (needed for runaway-loop detection, cost-per-artifact, and the error/command risk signals) require
  parsing `tool_use`/`tool_result` blocks. The current parser reads only `message.usage`. This is
  called out as its own PR (Phase 5) instead of being assumed.
- **A concrete `context_tokens_estimate` definition** (the trends export uses it everywhere but never
  defines it). Locked in §Data definitions below.
- **Liveness gap.** The most valuable advice ("compact now") is about the *active* session, but the app
  only re-ingests on startup/refresh. MVP advises on refresh; a filesystem watcher is Later.
- **Recommendation lifecycle.** Dedupe, acknowledge, expire — defined in the `Recommendation` entity.

---

## 1. Locked data definitions (resolve trends-export ambiguities once)

These are the load-bearing definitions every later phase references. They exist so no agent re-invents
them and so tests can pin them.

- **`context_tokens_estimate`** (per assistant turn) = `input_tokens + cache_read_input_tokens +
  cache_creation_input_tokens` from `message.usage` — i.e. tokens the model actually processed that
  turn. Series = these values in timestamp order within a Claude Code session. "Current context" = the
  value at the latest turn; "peak" = max over the session. **Derivable from existing data — no new
  extraction.**
- **`repo_name`** = last path segment of `cwd` (`C:\Data\repo\aijobparser` → `aijobparser`).
  **`branch`** = existing `gitBranch`. Both derivable now.
- **`model` split / `model_used`** = existing per-event `model`. Derivable now.
- **Subagent attribution** = fix BUG-2 first: stitch `…/<session>/subagents/agent-*.jsonl` turns into
  the parent prompt by parent linkage (verify `parentUuid`/parent `sessionId` on disk in the Phase-0
  spike). Per-subagent **token cost** then becomes trustworthy.
- **`agent_name` (typed: implementer, code-reviewer, …)** = the `subagent_type` argument of the parent's
  `Task` tool_use. Requires `tool_use` extraction (Phase 5). Until then, agents are identified only by
  `agent-<id>` file, and per-type ROI labels are deferred.
- **`task_type`** = deterministic heuristic over branch prefix (`fix/`,`feat/`,`docs/`…), prompt
  keywords, and agent type; user-overridable. Phase 3. Buckets: `planning, implementation, code_review,
  security_review, testing, documentation, release, debugging, automation, unknown`.
- **`command` / `error_signature` / `files_changed_count`** = parsed from `tool_use` (Bash command,
  Edit/Write paths) and `tool_result` (error text, normalized to a signature) blocks. **New extraction —
  Phase 5.** Gates runaway-loop detection and cost-per-artifact.
- **Notional cost** = existing per-turn formula in `pricing.py` / `pricing.json`. Always estimate.

### Data availability ladder (drives the phase order)
| Advisor input | Available now | Derivable now (cheap) | Needs parser expansion | Out of scope (MVP) |
|---|---|---|---|---|
| tokens (in/out/cache r/w), model, cost | ✅ | | | |
| 5h windows, weekly per-model | ✅ | | | |
| repo_name, branch | | ✅ (cwd, gitBranch) | | |
| context_tokens_estimate | | ✅ (usage fields) | | |
| subagent token attribution | ⚠️ buggy (BUG-2) | ✅ after fix | | |
| task_type | | ✅ (heuristic) | | |
| typed agent_name | | | ✅ (Task tool_use) | |
| command history | | | ✅ (Bash tool_use) | |
| error signatures | | | ✅ (tool_result) | |
| files changed / artifacts | | | ✅ (Edit/Write tool_use) | |
| PR created / merged | | | | ✅ (needs git/GH; Later) |
| human-acceptance signal | | | | ✅ (no source; Later) |

---

## 2. Capabilities

Compact template per capability: **Purpose · Inputs · Output · Recommendation logic · Acceptance ·
Priority · Phase · Risks/deps.** Priority labels: `MVP`, `Phase 2`, `Phase 3`, `Later`. (Priority is the
value bucket; Phase is the roadmap phase where it is built.)

### C1 — Usage Forecasting `MVP` · Phase 3
- **Purpose:** predict whether the user hits the weekly limit before reset; advise safe-to-continue.
- **Inputs:** current weekly/session usage %, reset ETAs, recent token rate (1h/6h/24h deltas), active
  session count, notional cost last 24h. (All from existing windows + `/usage/current`.)
- **Output:** projected weekly %, time-to-50/80/90/100%, safe-remaining-budget label, one-line advice.
- **Recommendation logic:** projected_weekly ≥80 → warning ("reduce subagents, compact, avoid
  long-context automation"); ≥95 → critical ("stop non-essential automation until reset").
- **Acceptance:** dashboard shows projected weekly % at current pace; shows the four time-to-threshold
  values; emits a plain-English recommendation; degrades gracefully when caps are unknown (absolute
  totals + reset countdown, no fake %).
- **Risks/deps:** caps are estimates (3-layer strategy); needs BUG-5 timestamp fix for correct windows.

### C2 — Session Risk Scoring `MVP`(partial) · Phase 3 + Phase 5
- **Purpose:** one 0–100 score + Low/Med/High/Critical label per active/recent session.
- **Inputs (weighted, per trends scoring model):** context size (30), subagent fan-out (25), repeated
  errors (20), cost-since-last-file-change (15), weekly usage % (10).
- **Output:** score, level, the top contributing factors, plain-English recommendation.
- **Recommendation logic:** map label → feed action (High → "compact + stop spawning agents";
  Critical → "pause, save handoff, human review").
- **Acceptance:** score computed deterministically from the weights; unit tests pin each threshold
  band; label + reason render on the session row.
- **Priority/Phase split:** the context + fan-out + weekly factors ship `MVP` in Phase 3 (data
  available). The **repeated-errors** and **cost-since-last-file-change** factors need command/error/
  file-change extraction → fold in at Phase 5; until then they contribute 0 and the score notes
  "partial signals."
- **Risks/deps:** do not conflate with the AI `prompt_score`.

### C3 — Context Bloat Tracker `MVP` · Phase 2
- **Purpose:** show context growth within a session and warn before every follow-up gets expensive.
- **Inputs:** `context_tokens_estimate` series (per §1), per-turn cost.
- **Output:** context-size-over-time line; banded notes at 50k/100k/150k/180k; "cost per prompt grew N×"
  summary.
- **Recommendation logic:** ≥150k → "run /compact"; ≥180k → "clear or split."
- **Acceptance:** the series renders per session; threshold notes appear at the right bands; the
  cost-growth ratio is computed from real turns.
- **Risks/deps:** estimate only (true context includes system prompt/tools we cannot see) — label it.

### C4 — Compact / Clear / Split Recommendation Engine `MVP` · Phase 2
- **Purpose:** the deterministic core that turns CTA from passive into active; one verdict per session.
- **Inputs:** context estimate, repo/branch/task changes within a session, active-task continuity,
  repeated-error count (Phase 5 signal).
- **Output:** one of `Continue · Compact now · Clear after saving handoff · Split this task · Stop and
  ask for human review`, with severity + reason + evidence.
- **Recommendation logic:** compact if context ≥150k and task still active; clear if repo/branch/topic
  changed under high context; split if a session spans ≥3 task types; pause if same error ≥3 (Phase 5).
- **Acceptance:** rules implemented as pure functions with unit tests for each trigger; verdict emitted
  to the recommendation feed (C12).
- **Risks/deps:** split/pause sharpen once Phase 5 extraction lands.

### C5 — Subagent Fan-Out & Multiplier `Phase 2` · Phase 4 (blocked on BUG-2 fix)
- **Purpose:** show how much one prompt's usage multiplies when subagents fan out.
- **Inputs:** parent session id, subagent session ids, per-subagent tokens/cost (trustworthy only after
  BUG-2 fix), fan-out count.
- **Output:** multiplier (= total / parent-only), fan-out count, per-subagent cost bars, fan-out tree
  when linkage supports it.
- **Recommendation logic:** multiplier ≥3 → "use fewer subagents / cap fan-out"; fan-out ≥6 → "split
  into staged tasks."
- **Acceptance:** multiplier matches a hand-computed fixture; tree renders parent→children; warnings
  fire at the thresholds.
- **Risks/deps:** **hard-blocked on Phase 1 BUG-2 fix**; typed agent labels need Phase 5.

### C6 — Agent ROI Ranking `Phase 3` · Phase 4 (cost) + Phase 5 (ROI)
- **Purpose:** which agents produce useful output relative to cost; which to disable overnight.
- **Inputs:** agent tokens/cost (Phase 4); artifacts/defects/tests/docs + acceptance (Phase 5).
- **Output:** per-agent cost, useful-output count, cost-per-useful-output, keep/reduce/disable label.
- **Recommendation logic:** `agent_efficiency_score` (trends weights); flag high-cost-low-output agents
  for overnight disable.
- **Acceptance:** cost ranking ships Phase 4; the ROI/efficiency column lights up only when Phase-5
  artifact signals exist (else shows "cost only — output not yet measured").
- **Risks/deps:** "useful output" is inferred, not authoritative — never present as a grade of the agent.

### C7 — Cost by Repo / Branch / Task Type `MVP`(repo/branch) · Phase 1 + Phase 3 (task)
- **Purpose:** attribute spend to where it happens; surface runaway branches and expensive automation.
- **Inputs:** repo_name, branch (Phase 1, cheap); task_type (Phase 3, heuristic); tokens/cost.
- **Output:** ranked tables + trend; per-repo/branch budget status (ties to C11).
- **Recommendation logic:** over-budget repo/branch → budget warning in the feed.
- **Acceptance:** top repos and branches by notional cost render and sort; task-type breakdown appears
  after the classifier ships; numbers reconcile with prompt totals.
- **Risks/deps:** task classification is heuristic + user-overridable.

### C8 — Runaway / Wasted-Loop Detection `Phase 3` · Phase 5
- **Purpose:** catch high-cost loops (repeated command/error, no file changes) before they burn weekly.
- **Inputs:** repeated command count, repeated error count, events-since-last-file-change,
  cost-since-last-meaningful-change. **All require Phase 5 extraction.**
- **Output:** runaway flag, loop type, evidence list, stop recommendation.
- **Recommendation logic:** error ≥3 AND no file change → critical "stop, human review"; cost-since-
  change ≥$2 AND events-since-change ≥20 → warning "summarize blocker and pause."
- **Acceptance:** flags fire on a synthetic loop fixture; evidence cites the actual repeated
  command/error.
- **Risks/deps:** **hard-blocked on Phase 5 `command_events`/error extraction.**

### C9 — Model Recommendation History `Phase 2` · Phase 4
- **Purpose:** find Opus-overkill / Sonnet-underpowered mismatches by task type.
- **Inputs:** task_type (Phase 3), model_used (now), simple complexity heuristic (prompt length /
  architecture-keyword flag).
- **Output:** recommended vs actual model, mismatch flag, potential-savings estimate, advice.
- **Recommendation logic:** actual=Opus AND task=implementation AND no architecture-decision keyword →
  "switch to Sonnet"; docs/simple-edit on Opus → "Sonnet/Haiku would suffice."
- **Acceptance:** per-task recommended/actual table; an aggregate ("N% of recent Opus usage likely
  Sonnet-fine"); recommendations are advisory only.
- **Risks/deps:** depends on task_type (Phase 3); keep heuristics conservative to avoid bad advice.

### C10 — Cost per Outcome / Artifact `Phase 3` · Phase 5
- **Purpose:** tokens/cost per useful output (file changed, PR, docs refresh, bugfix, failed loop).
- **Inputs:** files created/modified (Phase 5 from Edit/Write tool_use); cost. PR/merge = Later.
- **Output:** cost per file-change, cost per failed loop; PR/release rows when a source exists.
- **Recommendation logic:** none directly; feeds C6 ROI and C8 waste signals.
- **Acceptance:** MVP-of-phase = cost-per-file-changed only; do not over-engineer artifact detection.
- **Risks/deps:** PR/merge/human-acceptance are Later (no local source).

### C11 — Budget Guardrails (advice-only) `MVP` · Phase 3
- **Purpose:** stop one repo/automation from eating the weekly limit; warn before expensive actions.
- **Inputs:** per-scope soft caps (session/repo daily/repo weekly/automation run), current spend.
- **Output:** budget status, remaining, the **stop conditions** (as advice the user wires into Claude
  Code), recommendation.
- **Recommendation logic:** spend ≥ soft cap → warning; emit the matching stop-condition text.
- **Acceptance:** `BudgetRule` rows are user-editable; status computes against current spend; crossing a
  cap emits exactly one feed item (deduped).
- **Risks/deps:** **the app advises; it cannot enforce a stop** — say so in the UI. Enforcement examples
  live in the token-guardrails file.

### C12 — Advisor Recommendation Feed `MVP` · Phase 2 (then fed by every later phase)
- **Purpose:** one centralized, deduped, actionable surface — the structural heart of "advisor."
- **Inputs:** `Recommendation` rows emitted by C1–C11.
- **Output:** feed of `{severity, type, message, reason, evidence, suggested_action, estimated_benefit,
  acknowledged}`, newest/most-severe first.
- **Recommendation logic:** producers write rules; the feed dedupes by `(session_id, type)` within a
  window and supports acknowledge/expire.
- **Acceptance:** a single API returns the feed; each item has severity + reason + evidence + action;
  acknowledging hides it; no duplicate spam.
- **Risks/deps:** define lifecycle early (Phase 2) so later phases just emit into it.

---

## 3. Charts & visualizations

For each: **purpose · data · MVP · future.** Build charts *after* the underlying calc is tested (the UI
is a thin view over a tested aggregate). Existing stack: Recharts (line/bar/donut already in use).

| Chart | Purpose | Data | MVP | Future |
|---|---|---|---|---|
| Tokens over time | spot spikes | per-turn tokens (now) | line, per window | brush/zoom, annotations |
| Notional cost over time | $ spikes | per-turn cost (now) | line | overlay reset markers |
| Cost by repo | expensive projects | repo_name (P1) | bar | drill to sessions |
| Cost by branch | runaway branches | branch (P1) | bar | flag over-budget branches |
| Cost by task type | work-type mix | task_type (P3) | bar | trend by week |
| Tokens by agent | agent burn | subagent tokens (P1 fix) | bar | typed labels (P5) |
| Subagent multiplier | fan-out cost | parent vs child (P1 fix) | number + bars | fan-out tree |
| Context size over time | context bloat | context estimate (P1) | line + threshold bands | per-prompt cost overlay |
| Cache read/write over time | cache behavior | cache r/w (now) | dual line | churn highlight |
| Cost per prompt over time | when prompts get pricey | per-prompt cost (now) | line | correlate w/ context |
| Failed-loop timeline | wasted loops | repeated err/cmd (P5) | markers | cluster by signature |
| Model usage split | Opus/Sonnet/Haiku mix | model (now) | donut | by task type |
| Artifact output per session | productivity, not just cost | files changed (P5) | bar | cost-per-artifact overlay |
| Weekly burn forecast | limit risk | windows + rate (P3) | projected line vs cap | confidence band |
| Session risk history | risk trend | risk score (P3) | sparkline per session | factor breakdown |

---

## 4. Data model

**Principle:** extend the existing schema; never stand up a parallel one. Existing tables stay
authoritative for tokens/cost. New columns are additive and nullable, populated as phases land.

### Keep & extend (existing)
| Entity (table) | Purpose | Add for advisor | MVP/Future |
|---|---|---|---|
| `events` | one assistant turn | `repo_name`, `context_tokens_estimate`, `task_type`(null), `agent_name`(null) | MVP cols P1; agent/task as their phases land |
| `prompts` | user turn + assistant span (subagent rollup) | corrected subagent totals (BUG-2); `has_subagents`, `subagent_fanout` | P1 |
| `sessions`(derived) | per `sessionId` | `risk_score`(null), `task_type`(null) | P3 |
| `windows` | 5h rolling | (no change) | — |
| `reviews` | AI prompt score | (no change; keep distinct from risk) | — |
| `settings` | user config (persisted) | budget toggles | P3 |

### New entities
| Entity (table) | Purpose | Key fields | Relationships | MVP/Future |
|---|---|---|---|---|
| `recommendations` | the feed (C12) | id, session_id?, created_at, severity, type, message, evidence(json), estimated_benefit, acknowledged | many→session | **MVP (Phase 2)** |
| `budget_rules` | caps (C11) | id, scope_type(repo/branch/agent/automation/global), scope_value, daily_cap, weekly_cap, max_cost_per_run, max_context_tokens, max_repeated_errors, max_no_change_cost, enabled | scope→repo/branch/agent | MVP (Phase 3) |
| `command_events` | commands + errors (C8) | id, session_id, ts, command?, error_signature?, files_changed_count, tokens_delta, cost_delta | many→session | Phase 5 |
| `artifacts` | outputs (C10) | id, session_id, repo_name, artifact_type, path, created_or_modified | many→session | Phase 5 |

Notes: `RepoUsage`/`BranchUsage`/`AgentUsage`/`ModelUsage` from the trends export are **materialized
views / GROUP BY queries**, not tables — do not persist redundant rollups. `TokenUsage`/`CacheUsage` are
already columns on `events`. `TaskClassification` is a function + the `task_type` column, not a table.

---

## 5. Phased roadmap

Each phase is small enough for a focused session. **Phases gate on the prior phase's tests being
green.** The orchestrator decomposition (one `## PR<N>` per chunk) is in
[consolidated-advisor-plan.orchestration.md](consolidated-advisor-plan.orchestration.md); backlog IDs in
brackets map to [consolidated-advisor-backlog.json](consolidated-advisor-backlog.json).

### Phase 0 — Baseline Audit & Safety Net
- **Goal:** make change safe — pin current numbers with tests, and *verify what the data actually
  contains* before building on assumptions.
- **Deliverables:** `backend/tests/` (pytest) for parser/cost/windows + CI; a short
  `docs/plans/handoffs/phase0-data-audit.md` answering: do sidechain events carry a parent link? is
  `context_tokens_estimate` derivable as defined? are `tool_use`/`tool_result` blocks present and
  parseable for commands/errors/file-changes? [CTA-001, CTA-002, CTA-003]
- **Files likely touched:** `backend/tests/*`, `.github/workflows/ci.yml`, (read-only) `parser.py`,
  `sessions.py`, real `~/.claude/projects`.
- **Agents:** test-engineer (suite), Explore/general-purpose (read-only data spike).
- **Acceptance:** `pytest` green in CI on synthetic fixtures; the audit doc states, with evidence, the
  exact derivation path (or blocker) for each Phase-1/Phase-5 input.
- **Stop conditions:** if subagent linkage is *not* present on disk, stop and surface it (changes the
  BUG-2 fix design); do not guess. No real transcripts committed to `tests/`.

### Phase 1 — Core Metrics Foundation (harden + cheap attribution)
- **Goal:** trustworthy core + the cheap, high-value fields the advisor needs.
- **Deliverables:** BUG-5 timestamp normalization; BUG-4 partial-line safety; BUG-3 upsert; BUG-1
  incremental rebuild + BUG-6 ingest lock; **BUG-2 subagent attribution fix**; derive `repo_name`,
  `context_tokens_estimate`; **SEC-1 `_redact_secrets()`** (release-blocking) + data minimization.
  [CTA-004…CTA-010]
- **Files likely touched:** `parser.py`, `sessions.py`, `db.py` (additive migration), `pricing.py`(read).
- **Agents:** implementer (per workstream), security-architect (review SEC-1), test-engineer.
- **Acceptance:** subagent tokens roll up to the parent on a cross-session fixture; windows correct
  under mixed timestamp formats; redaction masks each pattern with a test; new columns populate on
  re-ingest; full-vs-incremental reconciliation test passes.
- **Stop conditions:** if a migration would touch the 117 MB live `advisor.db`, back it up first; stop
  before dropping any column a `SELECT *` consumer reads (grep first).

### Phase 2 — Advisor Rules Engine (passive → active)
- **Goal:** the deterministic recommendation core + the feed surface.
- **Deliverables:** `recommendations` table + `advisor.py` rules engine; Context Bloat Tracker (C3);
  Compact/Clear/Split engine (C4); Recommendation Feed API (C12) with dedupe/ack/expire. [CTA-011…CTA-014]
- **Files likely touched:** `backend/advisor.py` (new), `db.py` (recommendations table), `api.py`
  (feed routes), `sessions.py` (context series).
- **Agents:** implementer, test-engineer.
- **Acceptance:** each rule is a pure, unit-tested function; crossing 150k emits exactly one compact
  rec; topic/branch change under high context emits a clear rec; feed dedupes by `(session_id, type)`.
- **Stop conditions:** no LLM calls in the rules engine (deterministic only); stop before touching the
  reviewer/AI-score path.

### Phase 3 — Risk, Forecasting & Budget Guardrails
- **Goal:** forward-looking advice and attribution.
- **Deliverables:** Weekly + session burn forecast (C1); Session Risk Score (C2, available factors);
  `budget_rules` + per-repo/branch/automation caps (C11); task-type classifier + Cost by Task (C7).
  [CTA-015…CTA-019]
- **Files likely touched:** `backend/forecast.py`, `backend/risk.py`, `backend/budgets.py`,
  `backend/classify.py` (new), `api.py`, `limits.py`(read).
- **Agents:** implementer, test-engineer; security-architect for the budget/settings surface.
- **Acceptance:** projected weekly % + four time-to-thresholds render; risk score bands pinned by tests;
  budget status computes and emits one feed item per crossing; classifier is overridable.
- **Stop conditions:** caps remain estimates — keep the disclaimer; do not present forecast as a limit.

### Phase 4 — Agent / Subagent Analytics
- **Goal:** make subagent spend legible (now that attribution is fixed).
- **Deliverables:** Subagent Multiplier + fan-out (C5); Agent ROI cost-ranking (C6 cost side); Model
  Recommendation History (C9). [CTA-020…CTA-022]
- **Files likely touched:** `sessions.py` (rollups/views), `api.py`, `backend/agents.py` (new).
- **Agents:** implementer, test-engineer.
- **Acceptance:** multiplier matches a hand-computed fixture; fan-out tree renders; model-mismatch table
  + aggregate render; all advisory-only.
- **Stop conditions:** **do not start until BUG-2 fix (Phase 1) is verified green**; typed agent labels
  wait for Phase 5.

### Phase 5 — Outcome & ROI Analytics (new extraction)
- **Goal:** the data the runaway/ROI features need — `tool_use`/`tool_result` extraction.
- **Deliverables:** parser expansion → `command_events` + `artifacts` (commands, error signatures,
  files changed, typed `agent_name`); Runaway/Wasted-Loop Detection (C8); Cost-per-Artifact (C10);
  backfill C2's error/cost-since-change factors and C6 ROI. [CTA-023…CTA-027]
- **Files likely touched:** `parser.py` (tool blocks), `db.py` (new tables), `backend/loops.py`,
  `backend/outcomes.py` (new), `advisor.py` (new triggers).
- **Agents:** implementer (parser is the spike-then-build risk), test-engineer, security-architect
  (commands/errors may contain secrets → run the same redaction).
- **Acceptance:** runaway flags fire on a synthetic loop fixture citing the real repeated command/error;
  cost-per-file-changed computes; risk score gains its deferred factors.
- **Stop conditions:** keep MVP artifact detection simple (file-change counts only); PR/merge deferred.

### Phase 6 — UI Polish & Exports
- **Goal:** surface everything cleanly; ship exports and docs.
- **Deliverables:** advisor UI cards + recommendation feed view; the §3 charts; extend CSV export to new
  aggregates; README/docs refresh; unknown-model badge + hide-text toggle (whatcomesnext #4/#6) if not
  already landed. [CTA-028…CTA-031]
- **Files likely touched:** `frontend/src/pages/*`, `frontend/src/api.ts`, `export.py`, `README.md`.
- **Agents:** implementer (frontend), readme-specialist/docs-maintainer, code-reviewer.
- **Acceptance:** every chart reads a tested aggregate; feed view shows severity/reason/evidence/action
  + acknowledge; CSV includes the new scopes; README documents the advisor and its "estimate" caveats.
- **Stop conditions:** no backend logic changes in this phase — view layer only.

---

## 6. De-slop pass (what was cut, merged, or concretized)

- **Cut:** generic "AI-powered insights" → replaced by named deterministic rules with thresholds.
- **Cut:** persisting redundant `RepoUsage/BranchUsage/AgentUsage/ModelUsage` tables → these are GROUP BY
  queries/views.
- **Cut:** PR/merge/human-acceptance ROI from MVP → Later (no local source); ML scoring → Experimental.
- **Merged:** two "implementation phases" lists → one Phase 0–6 roadmap; duplicate cost-by-repo/branch,
  redaction, and "Claude implementation prompt" entries → single owners.
- **Concretized:** `context_tokens_estimate` now has a formula; subagent multiplier now has an explicit
  BUG-2 dependency; "budgets" reframed as advice-only; "runaway detection" tied to its real data
  prerequisite (Phase 5 extraction) instead of being assumed.
- **De-duplicated acceptance criteria:** each lives once on its capability; phases reference, not repeat.

---

## 7. Token-efficient execution requirements (for the agents that build this)

1. Plan first, code later — this file is the plan; do not re-plan in chat.
2. One PR-sized chunk per session (see the orchestration file's `## PR<N>` units).
3. Do not launch all agents at once; use the minimum agents per phase (most phases = one implementer +
   one test pass).
4. Deterministic calculations over LLM interpretation everywhere in the advisor core.
5. After each PR, write `docs/plans/handoffs/<pr>-handoff.md` (≤1 screen) and stop.
6. Compact before context exceeds 150k; clear when switching workstream (e.g. backend → frontend).
7. No repo-wide scans — open only the files named in the phase + `git diff`.
8. Do not paste this whole plan into prompts; link to the phase section and the backlog IDs.
9. Keep prompts verbose enough to prevent mistakes, not bloated (the agent-prompts file is the pattern).
10. CTA dogfoods its own rules: while building it, follow the thresholds in the token-guardrails file.

---

## 8. Quality bar / definition of done (per phase)

A phase is done when: its deliverables exist; every new number is pinned by a unit test against a
hand-computed fixture; the code-review + security checklist items in the agent-prompts file pass; a
handoff file is written; and `pytest` + `tsc -b` + `eslint` are green. Numbers the UI shows must never
be un-tested. Notional cost and caps must always carry the "estimate" label.
