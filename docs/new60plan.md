# ClaudeTokenAdvisor v6.0 - Issue-Resolution Plan (orchestrator-runnable)

> Dual-purpose document. The `## PR<N>` blocks below are the machine-readable run
> sequence for `Build-AutomationRepo` (AutomationOrchestrator schema). Everything
> outside those blocks is human context and is **ignored by the parser** (only
> `## PR<digit>` headings are parsed). Resolves all 17 open GitHub issues.
>
> Stack (already built, v1.0 shipped): Python + FastAPI + SQLite backend
> (`backend/`), React + Vite + Recharts frontend (`frontend/`). Data source: local
> Claude Code JSONL transcripts under `~/.claude/projects/`. This plan EXTENDS the
> existing codebase - it does not rebuild it.

---

## 0. Read this first - current reality

The repo is **not greenfield**. PRs 0-19 of the original build already shipped a mature
backend. Before planning new work, the existing surface was inspected so each PR below
*extends* real modules instead of duplicating them:

- **Existing tables** (`backend/db.py`): `events, prompts, sessions, windows, reviews,
  ingest_state, recommendations, budget_rules, task_type_overrides, command_events,
  artifacts`. Migrations are additive and idempotent via `_run_migrations`.
- **Existing modules** that several issues *think* are new but are partly built:
  `budgets.py` (budget rules + soft-cap recommendations), `runaway.py` (wasted-loop
  detection + evidence), `model_rec.py` (recommended-vs-actual model by task),
  `classify.py` (9 task types from branch/keywords), `advisor.py` (deterministic
  recommendation engine), `reviewer.py` (Anthropic AI prompt scorer, 1-10 + rubric,
  cached in `reviews`), `risk.py`, `forecast.py`, `agents.py`, `export.py`.
- **Existing routes** (`backend/api.py`, ~40 of them) include `/budget-rules*`,
  `/sessions/{id}/runaway`, `/sessions/{id}/risk`, `/model-recommendations/by-task`,
  `/cost/by-{repo,branch,task}`, `/recommendations/feed`, and `/prompts/{id}` which
  **already returns a per-prompt `cost_breakdown`** (input/output/cache-read/cache-write
  each with rate + cost).
- **Not yet built at all**: run/PR grouping across sessions, flag-file outcome parsing,
  zero-token lifecycle filtering, prompt encoding/truncation gates, deterministic prompt
  quality scoring, per-PR efficiency score, boilerplate dedup, run-timeline UI, API
  usage reconciliation table, paste-a-prompt live scorer.

**Two principles every PR must honor (also written into `CLAUDE.md` in PR0):**

1. **Advisory-only.** The app never enforces a live Claude Code stop. Budget/loop/runaway
   features emit *advice* (text the user wires into CLAUDE.md / settings). `budgets.py`
   already documents this; keep it.
2. **Notional cost.** Subscription usage is not billed per token, so all `$` figures are
   notional estimates - except real `response.usage` from the app's own API review calls
   (the basis for issue #1).

---

## 1. Issue -> PR mapping (all 17 covered)

| Issue | Title | PR | Disposition |
|------|-------|----|-------------|
| -    | (foundation: CLAUDE.md + run data model) | PR0 | new |
| #2   | FR-001 filter zero-token lifecycle sessions | PR1 | new logic on `sessions.py`/`api.py` |
| #3   | FR-002 PR run grouping across sessions | PR2 | new `runs`/`pr_runs` + correlation |
| #10  | FR-009 outcome tracking for PR sessions | PR3 | new flag-file parser, fills `pr_runs` |
| #4   | FR-003 initial prompt vs full session cost | PR4 | extend `cost_breakdown` + session split |
| #8   | FR-007 cache economics panel | PR4 | extend (cache fields already costed) |
| #5   | FR-004 detect prompt encoding corruption | PR5 | new `promptcheck.py` |
| #6   | FR-005 detect truncated PR scopes | PR5 | new (same module) |
| #11  | FR-010 prompt quality regression checks | PR6 | extend `promptcheck.py` + trends |
| #7   | FR-006 loop budget + runaway metrics | PR7 | extend `runaway.py` |
| #12  | FR-011 run-level budget guardrails | PR7 | extend `budgets.py` (`automation_run` scope) |
| #9   | FR-008 per-PR efficiency scoring | PR8 | new, consumes `pr_runs` |
| #14  | FR-013 model recommendation per PR task | PR9 | extend `model_rec.py` to per-run |
| #15  | FR-014 boilerplate dedup advisor | PR10 | new analysis over `prompts` |
| #13  | FR-012 scheduler/run timeline viz | PR11 | new frontend over PR2/PR3 data |
| #16  | FR-015 redflag-first failure reporting | PR12 | extend PR3 outcomes |
| #1   | API estimate reconciliation | PR13 | new `api_usage` table + Stats section |
| #17  | drag-in prompt to validate effectiveness | PR14 | new endpoint + top-of-page UI, reuses `reviewer.py` |

Ordering is dependency-safe: PR2 needs PR0's tables; PR3/PR8/PR11/PR12 need PR2; PR6 needs
PR5; PR8 needs PR4+PR7. PR13 and PR14 are self-contained and could run any time after PR0.

---

## 2. Shared contracts (authored once in PR0's `CLAUDE.md`)

Per the orchestrator's design there is **no global-context injection** - the only stable
shared channel between isolated PR sessions is the repo `CLAUDE.md`, auto-loaded every
headless session. PR0 writes it so later PRs reference contracts by name instead of
re-deriving them (the token-efficiency lever). It must contain:

- The advisory-only + notional-cost principles above.
- The **run data model**: `runs(run_id PK, repo, branch, start_time, end_time, pr_count,
  total_notional_cost, status, source)` and `pr_runs(id PK, run_id FK, pr_number,
  session_id, repo, branch, flag_status, status, review_score, notional_cost,
  total_tokens, runtime_minutes, loop_count, efficiency_score)`. `status` in
  {success, redflag, blocked, unknown}; `flag_status` in {green, red, unknown};
  `source` in {orchestrator, inferred}.
- The **flag-file convention** this advisor parses: the orchestrator writes
  `<repo>/.orchestrator/flags/greenflagpr<N>.md` / `redflagpr<N>.md` whose first line is
  exactly `STATUS: GREEN` / `STATUS: RED`. This is the authoritative outcome source when
  present; otherwise outcomes are `unknown`.
- The **commands**: backend tests `python -m pytest backend/tests -q`; frontend build
  `cd frontend && npm install && npm run build`; API tests use `fastapi.testclient`
  (see `backend/tests/test_fanout.py` for the pattern).
- The **issue-closing protocol**: only `gh issue close <N>` after that PR's Acceptance
  passes locally, with a comment referencing the work.
- The **migration rule**: schema changes are additive only, inside `_run_migrations`,
  guarded by a `PRAGMA table_info` existence check (never drop/alter existing columns).

---

## 3. How to run the orchestration

Prerequisites: PowerShell 7, the `claude` CLI authenticated, Node + Python deps installed
(`make install && make frontend-install`), and `ANTHROPIC_API_KEY` set in `.env` (only
PR13/PR14 actually call the API; all others degrade gracefully without it).

```powershell
Import-Module C:\Data\repo\AutomationOrchestrator\AutomationOrchestrator.psd1 -Force

# 1. Clean any prior run's flags/prompts/outputs (the repo already has greenflagpr0..pr19
#    from the v1.0 build; this plan reuses the pr0.. namespace, so reset first).
Reset-AutomationRepo -Repo C:\Data\repo\claudetokenadvisor -All

# 2. Validate the schema BEFORE running. Expect "15 PRs", ZERO warnings.
Get-AutomationPlan -Repo C:\Data\repo\claudetokenadvisor -PlanPath docs\new60plan.md

# 3. Run the chain. acceptEdits auto-accepts file writes; the -ClaudeArgs allow-list is
#    what lets each PR run tests, build, commit, and close its GitHub issue (without it,
#    PRs land uncommitted and cannot close issues - the known "manual finalize" gap).
Build-AutomationRepo `
  -Repo C:\Data\repo\claudetokenadvisor `
  -PlanPath docs\new60plan.md `
  -Model sonnet `
  -ClaudeArgs '--allowedTools','Bash(git *),Bash(gh *),Bash(python *),Bash(pytest *),Bash(npm *),Bash(curl *),Bash(make *)'
```

Notes:
- Each `## PR<N>` becomes one fresh `claude --print --permission-mode acceptEdits` session
  with the repo as CWD, gated on a `STATUS: GREEN` flag. The template owns the flag
  protocol - do not restate it in the PRs.
- Default model is Sonnet; scopes below are kept crisp/deterministic for that. Run a single
  deep-design PR on Opus if desired with `-From N -To N -Model opus`.
- **Safe push:** the user runs concurrent sessions on `main`. Each PR commits to the build
  branch; before any push, `git fetch` then confirm `git merge-base --is-ancestor
  origin/master HEAD` and only fast-forward. Never force-push.
- Resume a stuck chain with `-From <N>`; inspect outputs in `.orchestrator/outputs/`.

## 3a. Manual-build agent map (ignored by orchestrator)

If building by hand instead of via the chain, these bench agents fit: PR0/PR2/PR3/PR8
`implementer`; PR1/PR4/PR9 `implementer`; PR5/PR6/PR10 `implementer`+`test-engineer`;
PR7 `implementer`; PR11/PR14 frontend `implementer`; PR12 `implementer`; PR13 `implementer`.
Every PR ends with `code-reviewer` then `test-engineer`. The orchestrator itself runs ONE
general Sonnet session per PR and may spawn `code-reviewer` once - this map is only for
manual runs.

---

# Run sequence (parsed below this line)

## PR0 - Shared contracts and run-grouping data model

### Scope
- Create repo-root `CLAUDE.md` documenting the contracts in section 2 of this plan: advisory-only and notional-cost principles, the run/pr_runs data model, the `.orchestrator/flags` STATUS convention, the test/build commands, the issue-closing protocol, and the additive-migration rule.
- Add two additive tables in `backend/db.py` DDL plus `_run_migrations`: `runs(run_id TEXT PRIMARY KEY, repo TEXT, branch TEXT, start_time TEXT, end_time TEXT, pr_count INTEGER, total_notional_cost REAL, status TEXT, source TEXT)` and `pr_runs(id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, pr_number INTEGER, session_id TEXT, repo TEXT, branch TEXT, flag_status TEXT, status TEXT, review_score INTEGER, notional_cost REAL, total_tokens INTEGER, runtime_minutes REAL, loop_count INTEGER, efficiency_score REAL)`.
- Add indexes `idx_pr_runs_run ON pr_runs(run_id)` and `idx_pr_runs_session ON pr_runs(session_id)`; make every table/index creation `IF NOT EXISTS` so a second init is a no-op.
- Add idempotent upsert helpers `upsert_run(conn, run)` and `upsert_pr_run(conn, pr_run)` keyed on `run_id` / `(run_id, pr_number)`, following the existing `ON CONFLICT DO UPDATE` style.
- Do not change any existing route or existing table column; existing tests must pass unchanged.

### Gate
Clean working tree on a fresh build branch; `python -m pytest backend/tests -q` is green before edits.

### Acceptance
- `python -c "import backend.db as d; d.init_db(); d.init_db(); print('idempotent ok')"` runs without error.
- `python -c "import backend.db as d,sqlite3; d.init_db(); c=d.get_conn(); t={r[0] for r in c.execute(\"select name from sqlite_master where type='table'\")}; assert {'runs','pr_runs'} <= t, t; print('tables ok')"` prints `tables ok`.
- `python -m pytest backend/tests -q` passes with no regressions.
- Repo-root `CLAUDE.md` exists and mentions advisory-only, the `pr_runs` model, and the `STATUS: GREEN` flag convention.

### Handoff
Later PRs read conventions from `CLAUDE.md` and persist rollups into `runs`/`pr_runs` via the new upsert helpers.

## PR1 - FR-001 filter zero-token lifecycle sessions (closes #2)

### Scope
- Add an additive `is_lifecycle INTEGER DEFAULT 0` column to `sessions` via `_run_migrations` (existence-checked).
- In `backend/sessions.py`, during session rollup mark `is_lifecycle = 1` when the session's assistant token total is 0 and `notional_cost` is null or 0; persist it through `upsert_session`.
- In `backend/api.py`, exclude lifecycle sessions by default from `/sessions`, `/stats`, and `/windows` aggregates; accept `?include_lifecycle=true` to include them; add a `lifecycle_count` integer to the `/stats` response.
- In `frontend/src/api.ts` add the `include_lifecycle` param and a `lifecycle_count` field; in `frontend/src/pages/Sessions.tsx` (and the Dashboard totals) show "Lifecycle/empty sessions: N (show)" with the toggle defaulting to hidden.
- Add `backend/tests/test_lifecycle.py` covering: a zero-token session is flagged, excluded by default, included when the flag is set, and totals shift accordingly.

### Gate
PR0 green; `is_lifecycle` migration present; `python -m pytest backend/tests -q` green.

### Acceptance
- `python -m pytest backend/tests/test_lifecycle.py -q` passes.
- A TestClient call to `/stats` returns an integer `lifecycle_count`, and `/sessions` returns fewer rows by default than with `?include_lifecycle=true` when lifecycle rows exist.
- `cd frontend && npm run build` succeeds.
- `gh issue close 2` run after the above pass; `gh issue view 2 --json state` shows `CLOSED`.

### Handoff
Default analytics are lifecycle-clean; PR2 correlation can rely on real-usage sessions.

## PR2 - FR-002 PR run grouping across spawned sessions (closes #3)

### Scope
- Add `backend/runs.py` that reconstructs orchestration runs from data already in the DB plus, when present, the repo's `.orchestrator/` artifacts.
- Authoritative path: when `<repo>/.orchestrator/prompts/pr<N>.md` and `flags/*flagpr<N>.md` exist, derive one `runs` row and one `pr_runs` row per PR, linking each PR to the Claude Code `session_id(s)` whose `cwd` matches the repo and whose timestamps fall in that PR's window; set `source='orchestrator'`.
- Inferred path (no `.orchestrator/`): cluster non-lifecycle sessions sharing `repo_name` + `git_branch` into a run when consecutive starts are under a 30-minute gap; number `pr_number` by order; set `source='inferred'`, `flag_status='unknown'`.
- Persist via `upsert_run` / `upsert_pr_run`; roll up `pr_runs.notional_cost`, `total_tokens`, `runtime_minutes` from member sessions, and `runs.total_notional_cost` / `pr_count` from member PRs.
- Add routes `GET /runs` (rollup list, newest-first) and `GET /runs/{run_id}` (parent + child `pr_runs` with cost, tokens, runtime, review_score, status) reusing the existing `_rows_to_list` helper; distinguish initial-prompt cost from total PR cost in the child rows.
- Add `backend/tests/test_runs.py` with synthetic sessions for both the orchestrator and inferred paths.

### Gate
PR1 green; `runs`/`pr_runs` tables exist; pytest green.

### Acceptance
- `python -m pytest backend/tests/test_runs.py -q` passes, asserting a synthetic 20-PR fixture yields one parent run with 20 child `pr_runs`.
- TestClient `GET /runs` returns at least the synthetic run; `GET /runs/{run_id}` returns child rows each carrying `notional_cost`, `total_tokens`, `runtime_minutes`, and `pr_number`.
- Inferred-path test produces `source='inferred'` and `flag_status='unknown'` rows without crashing when `.orchestrator/` is absent.
- `gh issue close 3`; `gh issue view 3 --json state` shows `CLOSED`.

### Handoff
`runs`/`pr_runs` populated; PR3 fills `flag_status`/`status`, PR8 fills `efficiency_score`, PR11 renders the timeline.

## PR3 - FR-009 outcome tracking for PR sessions (closes #10)

### Scope
- Extend `backend/runs.py` with a flag-file parser that reads `<repo>/.orchestrator/flags/greenflagpr<N>.md` and `redflagpr<N>.md`, treating a first line of `STATUS: GREEN` / `STATUS: RED` as authoritative; tolerate missing/malformed files (skip, do not abort).
- Map each PR to `pr_runs.flag_status` (green/red/unknown) and `pr_runs.status` (success when green, redflag when red, blocked when a known-blocking marker is found, else unknown).
- Compute and expose run-level delivery metrics: cost per successful PR and cost per failed PR, plus counts by status.
- Add fields to `GET /runs/{run_id}` (per-PR `flag_status`, `status`, and the cost-per-outcome rollups) and surface status badges in the run detail view of `frontend/src/pages/` (extend the run UI shipped/extended around PR11; if PR11 not yet present, expose via the Advisor or Sessions page).
- Add `backend/tests/test_outcomes.py`: green/red/missing flag fixtures map to the correct status and cost-per-outcome math.

### Gate
PR2 green; `pr_runs` populated by `runs.py`; pytest green.

### Acceptance
- `python -m pytest backend/tests/test_outcomes.py -q` passes including a missing-flag-file case.
- TestClient `GET /runs/{run_id}` returns per-PR `status` in {success, redflag, blocked, unknown} and non-null cost-per-successful-PR when at least one green PR exists.
- `gh issue close 10`; `gh issue view 10 --json state` shows `CLOSED`.

### Handoff
Per-PR outcomes available; PR12 builds redflag-first summaries, PR8 uses `status` as an efficiency input.

## PR4 - FR-003 + FR-007 cost split and cache economics (closes #4, #8)

### Scope
- Extend the prompt drill-down: in `backend/api.py` `/prompts/{id}` add an `initial_prompt_share` block giving the prompt's notional cost, its parent session's total notional cost, and the percentage share, with a `flag_optimize_loop` boolean true when the initial prompt is under 10% of session cost.
- Add cache-economics aggregates: a `GET /cache-economics` route (and a per-run variant on `GET /runs/{run_id}`) returning cache_read_tokens, cache_write_5m/1h tokens, cache hit ratio (cache_read / total), and the repeated cache-write cost across a run's fresh sessions, reusing `pricing.compute_turn_cost`.
- Add an advisor rule in `backend/advisor.py` that explains whether cache behavior is healthy and estimates repeated fresh-session overhead, following the existing `Recommendation` shape and `save_recommendation` flow.
- In `frontend/src/pages/PromptDetail.tsx` show the initial-vs-session share; add a "Cache economics" `ChartCard` to `frontend/src/pages/Stats.tsx` (reuse Recharts + `fmtTokens`/`fmtCost`).
- Add `backend/tests/test_cost_split.py` and `backend/tests/test_cache_econ.py` with hand-computed expectations.

### Gate
PR1 green (lifecycle-clean totals); `cost_breakdown` present on `/prompts/{id}`; pytest green.

### Acceptance
- `python -m pytest backend/tests/test_cost_split.py backend/tests/test_cache_econ.py -q` passes.
- TestClient `/prompts/{id}` includes `initial_prompt_share` with `pct_of_session` and `flag_optimize_loop`; `/cache-economics` returns a numeric `cache_hit_ratio`.
- `cd frontend && npm run build` succeeds.
- `gh issue close 4 && gh issue close 8`; both show `CLOSED`.

### Handoff
Cache + cost-split metrics available as efficiency-score inputs for PR8.

## PR5 - FR-004 + FR-005 prompt encoding and truncation gates (closes #5, #6)

### Scope
- Add `backend/promptcheck.py` with pure deterministic functions: `scan_encoding(text)` flags replacement chars (U+FFFD), common mojibake sequences, broken bullets/arrows, and malformed markdown, returning count + locations + an ASCII-safe preview; `scan_truncation(text)` flags scope bullets ending in dangling conjunctions/commas/open parens or unbalanced markdown, returning a 0-1 truncation_score + the suspicious line + a blocking_reason.
- Add an additive `quality TEXT` (JSON) column to `prompts` via `_run_migrations`; store the latest scan summary there on ingest or on demand.
- Add routes `GET /prompts/{id}/safety` returning both scans, and a batch `GET /prompts/safety/summary` for counts above threshold; gate nothing live (advisory) but expose a `would_block` boolean for users who wire it into their own flow.
- In `frontend/src/pages/PromptDetail.tsx` highlight corrupted characters and the suspicious truncated line; show suggested ASCII-safe replacement.
- Add `backend/tests/test_promptcheck.py` with mojibake, clean, and mid-sentence-truncated fixtures.

### Gate
PR0 green (`quality` migration pattern available); pytest green.

### Acceptance
- `python -m pytest backend/tests/test_promptcheck.py -q` passes, asserting a known-mojibake string yields `encoding_warning_count > 0` and a clean string yields 0.
- TestClient `/prompts/{id}/safety` returns `encoding` and `truncation` blocks with `would_block` reflecting the threshold.
- `cd frontend && npm run build` succeeds.
- `gh issue close 5 && gh issue close 6`; both show `CLOSED`.

### Handoff
`promptcheck.py` provides the deterministic checks PR6 aggregates into quality scoring.

## PR6 - FR-010 prompt quality regression checks (closes #11)

### Scope
- Extend `backend/promptcheck.py` with `score_quality(text)` running deterministic checks: has_single_pr_scope, has_acceptance_criteria, has_gate_or_precondition, has_stop_condition, has_loop_budget, has_encoding_artifacts (from PR5), has_truncation_risk (from PR5), has_repeated_boilerplate; return a per-check pass/fail map, a 0-10 deterministic score, and rewrite suggestions - no LLM call.
- Persist the check map + score into the `prompts.quality` JSON column; expose `GET /prompts/{id}/quality` and a `GET /quality/trends` route returning average deterministic score over time (weekly buckets).
- Keep AI review (`reviewer.py`) strictly optional and unchanged: deterministic warnings must render with no API key.
- In `frontend/src/pages/PromptDetail.tsx` show the check list + deterministic score; add a quality-trend line to `frontend/src/pages/Stats.tsx`.
- Add `backend/tests/test_quality.py` covering each check and the trend aggregation.

### Gate
PR5 green (`promptcheck.py` + `quality` column exist); pytest green.

### Acceptance
- `python -m pytest backend/tests/test_quality.py -q` passes, asserting a prompt missing acceptance criteria fails `has_acceptance_criteria` and scores lower than a complete one.
- TestClient `/prompts/{id}/quality` returns the check map with no API key configured; `/quality/trends` returns time-bucketed averages.
- `cd frontend && npm run build` succeeds.
- `gh issue close 11`; shows `CLOSED`.

### Handoff
Deterministic prompt quality score feeds PR8 efficiency inputs and PR10 boilerplate detection.

## PR7 - FR-006 + FR-011 loop budget and run-level guardrails (closes #7, #12)

### Scope
- Extend `backend/runaway.py` to count, per session and per `pr_runs` row, implementation-review-fix cycles and subagent calls (from `command_events` Task tool_use rows), and persist `loop_count` into `pr_runs`; add config-able thresholds defaulting to max_fix_cycles 2, max_code_reviewer_calls 1, max_runtime_minutes_per_pr 15, max_notional_cost_per_pr 6.00.
- Add a `loop_budget` advisor rule (in `advisor.py`) that flags a PR/session exceeding the loop budget, reusing the `Recommendation` shape.
- Extend `backend/budgets.py`: the `automation_run` scope already exists; add run-level evaluation that maps a budget rule to a `runs` row, computes warn_at_percent 75 / stop_at_percent 100 status, identifies which PR crossed the threshold, and writes a machine-readable stop report (JSON) under `.orchestrator/` plus a resume-strategy advisory.
- Expose `GET /runs/{run_id}/budget-status` (warn/stop/which-PR) and ensure `/budget-rules/status` reflects run-level rules; surface loop_count + budget badges in the run UI.
- Add `backend/tests/test_loop_budget.py` and extend `backend/tests/test_budgets.py` for the run-level path.

### Gate
PR2 green (`pr_runs`), PR3 green (status) recommended; pytest green.

### Acceptance
- `python -m pytest backend/tests/test_loop_budget.py backend/tests/test_budgets.py -q` passes, asserting a synthetic run over cap reports the crossing PR and `over_budget=true`.
- TestClient `GET /runs/{run_id}/budget-status` returns `pct_used`, `warn`/`stop` booleans, and `crossing_pr_number`.
- A stop-report JSON is written and is valid JSON; advice text states the app advises only and cannot stop a live run.
- `gh issue close 7 && gh issue close 12`; both show `CLOSED`.

### Handoff
`pr_runs.loop_count` populated and run budgets evaluable; PR8 uses loop_count + budget status as efficiency inputs.

## PR8 - FR-008 per-PR efficiency scoring (closes #9)

### Scope
- Add `backend/efficiency.py` computing a 1-10 efficiency score per `pr_runs` row, normalizing cost_per_pr, tokens_per_pr, runtime_minutes, cache_hit_ratio (PR4), review_score, status (PR3), redflag_status, and loop_count (PR7) against the run's peers; document the formula and weights inline.
- Persist into `pr_runs.efficiency_score`; flag the top-3 most expensive and least efficient PRs in a run; add an advisor explanation of why a PR scored poorly via `advisor.py`.
- Expose efficiency_score + outlier flags on `GET /runs/{run_id}`; add `GET /runs/{run_id}/efficiency` returning the ranked list with per-PR rationale.
- Surface the ranked PRs + score in the run detail UI (extend PR11's page, or Advisor page if earlier).
- Add `backend/tests/test_efficiency.py` asserting a cheap clean green PR outscores an expensive red looping PR.

### Gate
PR4 green (cache/cost inputs), PR7 green (loop_count) ; pytest green.

### Acceptance
- `python -m pytest backend/tests/test_efficiency.py -q` passes, asserting monotonic ordering on the synthetic fixture and scores bounded to 1-10.
- TestClient `GET /runs/{run_id}/efficiency` returns ranked PRs each with a numeric score and a rationale string; top-3 expensive/inefficient flags are present.
- `gh issue close 9`; shows `CLOSED`.

### Handoff
`pr_runs.efficiency_score` populated; the run timeline (PR11) can color PRs by efficiency.

## PR9 - FR-013 model recommendation per PR task type (closes #14)

### Scope
- Extend `backend/model_rec.py` (which already maps recommended-vs-actual model by task across sessions) to roll up per `pr_runs` row: classify each PR via `classify.py` (task types already include planning/implementation/code_review/security_review/testing/documentation/release/debugging/automation), attach recommended model, actual model used, and a mismatch flag.
- Add per-run potential-savings: sum notional cost that would shift if mismatched PRs used the recommended cheaper model (using `pricing.json` rates), exposed as a dollar estimate with the advisory-only caveat.
- Expose `GET /runs/{run_id}/model-recommendations` and extend the existing `/model-recommendations/by-task` to accept an optional `run_id`.
- Show per-PR task classification + recommended-vs-actual + run savings in the run UI.
- Add `backend/tests/test_model_rec_run.py` for the per-run rollup and savings math.

### Gate
PR2 green (`pr_runs`); `model_rec.py`/`classify.py` importable; pytest green.

### Acceptance
- `python -m pytest backend/tests/test_model_rec_run.py -q` passes, asserting a docs PR run on Opus is flagged as a mismatch with a positive savings estimate.
- TestClient `GET /runs/{run_id}/model-recommendations` returns per-PR task_type, recommended_model, actual model, has_mismatch, and a run-level `potential_savings_usd`.
- `gh issue close 14`; shows `CLOSED`.

### Handoff
Per-run model guidance available alongside efficiency scoring in the run view.

## PR10 - FR-014 prompt boilerplate deduplication advisor (closes #15)

### Scope
- Add `backend/dedup.py` that hashes normalized prompt sections (split on blank lines / markdown headers) across `prompts`, finds sections repeated across many prompts, and estimates repeated token cost (token count * occurrences * representative rate from `pricing.json`).
- For each repeated section, suggest the exact content to move into shared context (CLAUDE.md / plan.md / a shared prompt prefix) with the estimated token + notional-cost saving.
- Expose `GET /advisor/boilerplate` returning ranked repeated sections with `repeated_token_count`, occurrence count, and the move-to suggestion; integrate into the `recommendations` feed via `advisor.py`.
- Surface the top repeated sections + savings in `frontend/src/pages/Advisor.tsx`.
- Add `backend/tests/test_dedup.py` with fixtures containing an identical boilerplate block across several prompts.

### Gate
PR0 green; `prompts` populated; pytest green.

### Acceptance
- `python -m pytest backend/tests/test_dedup.py -q` passes, asserting a block repeated in N prompts is detected with `occurrences == N` and a positive `repeated_token_count`.
- TestClient `GET /advisor/boilerplate` returns ranked sections each with a concrete move-to suggestion and estimated saving.
- `cd frontend && npm run build` succeeds.
- `gh issue close 15`; shows `CLOSED`.

### Handoff
Boilerplate savings surfaced in the advisor feed.

## PR11 - FR-012 scheduler/run timeline visualization (closes #13)

### Scope
- Add a `frontend/src/pages/Timeline.tsx` route (and nav entry in `frontend/src/components/Nav.tsx`) that calls `GET /runs` and `GET /runs/{run_id}` and renders a per-run timeline: each PR as a bar positioned by start/end with runtime, status color (from PR3), and notional cost.
- Visually distinguish lifecycle/empty sessions (PR1) and highlight long-running or high-cost PRs (and low efficiency from PR8 when present).
- Show gaps, retries, and failed attempts; clicking a PR drills to its session then prompt (reuse existing PromptDetail navigation).
- Add `frontend/src/api.ts` functions `getRuns()` / `getRun(run_id)` with TS interfaces mirroring the PR2/PR3 responses.
- No backend change beyond what PR2/PR3 already expose; if a needed field is missing, add it additively to `GET /runs/{run_id}`.

### Gate
PR2 + PR3 green (run + outcome data on the API); pytest green; `frontend` builds.

### Acceptance
- `cd frontend && npm run build` succeeds with the new route wired into the nav.
- With a seeded run, the timeline renders all PRs in order, empty sessions are visually distinct, and status colors match `GET /runs/{run_id}`.
- `gh issue close 13`; shows `CLOSED`.

### Handoff
Run timeline is the home for efficiency (PR8) and redflag (PR12) surfacing.

## PR12 - FR-015 redflag-first failure reporting (closes #16)

### Scope
- Add `backend/failures.py` that, for each red/blocked `pr_runs` row (PR3), produces a compact one-line reason from the redflag file body and any failed acceptance markers, plus a recommended human next action.
- Expose `GET /runs/{run_id}/failures` returning, redflag-first, each failed PR with: one_line_reason, recommended_action, and links (ids) to the detailed prompt/session; include all redflags in a run-level summary.
- Surface a "Failures" panel at the top of the run view (Timeline/run detail) listing failed PRs before successful ones, each linking to its prompt/session.
- Add `backend/tests/test_failures.py` with a red-flag fixture asserting a non-empty one-line reason and a recommended action.

### Gate
PR3 green (outcomes/status), PR11 green (run view) recommended; pytest green.

### Acceptance
- `python -m pytest backend/tests/test_failures.py -q` passes.
- TestClient `GET /runs/{run_id}/failures` returns redflag-first entries each with `one_line_reason`, `recommended_action`, and a session/prompt link id; the run summary lists every redflag.
- `cd frontend && npm run build` succeeds.
- `gh issue close 16`; shows `CLOSED`.

### Handoff
Failure triage complete; overnight runs are reviewable at a glance.

## PR13 - API estimate reconciliation (closes #1)

### Scope
- Add an additive `api_usage` table in `backend/db.py` per issue #1 DDL (id, timestamp, model, input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens, cost_usd, source DEFAULT 'review') plus `idx_api_usage_ts`.
- In `backend/reviewer.py`, after `client.messages.create(...)` capture `response.usage`, cost it via `pricing.compute_turn_cost`, and insert a row into `api_usage` wrapped in try/except so a logging failure never breaks the review.
- Add `GET /api/usage` (over_time + by_model + totals from real review calls) and `GET /api/cost-estimate` (basis + daily/weekly/monthly projection + by_model + by_workspace from transcript tokens * real `pricing.json` rates); `?review=true` adds an AI narrative gated on a configured key, degrading to `ai_narrative=null` on any failure.
- In `frontend/src/api.ts` add `getApiUsage()` / `getCostEstimate()` + types; in `frontend/src/pages/Stats.tsx` add an additive "API Usage & Cost" section (actual-spend chart + estimate card with empty states), leaving existing notional/subscription charts unchanged.
- Add `backend/tests/test_api_usage.py` covering insert-on-review, `/api/usage` totals, and `/api/cost-estimate` numeric projection with no key (ai_narrative null).

### Gate
PR0 green; `reviewer.py` + `pricing.compute_turn_cost` importable; pytest green.

### Acceptance
- `python -m pytest backend/tests/test_api_usage.py -q` passes, including the no-key numeric-estimate path (`ai_narrative` is null, numbers still present).
- TestClient `GET /api/usage` returns `over_time`/`by_model`/`totals`; `GET /api/cost-estimate?window_days=30` returns daily/weekly/monthly USD.
- `cd frontend && npm run build` succeeds; no new package dependencies were added.
- `gh issue close 1`; shows `CLOSED`.

### Handoff
Real-vs-estimated API cost surfaced on Stats; reconciliation independent of subscription view.

## PR14 - Drag-in prompt live scorer (closes #17)

### Scope
- Add `POST /score-draft` to `backend/api.py` accepting `{prompt_text, model?}`; it runs the deterministic checks from `promptcheck.py` (PR6) always, and when an API key is configured also calls `reviewer.py`'s scorer on the pasted text (not persisted to `reviews`, since there is no `prompt_uuid`) returning score, verdict, issues, and rewrite_suggestions.
- Return a combined payload: deterministic score + check map, optional AI score (1-10) matching the existing rubric shape, and a single consolidated reworded-prompt suggestion field.
- Redact secrets via `redact.py` before any external call; degrade cleanly to deterministic-only with no key.
- Add a new top section on `frontend/src/pages/Advisor.tsx` (or a dedicated "Score a draft" card on the dashboard): a textarea to paste a prompt, a model selector (sonnet/opus), a Score button, the resulting score + issues, and a "Suggested rewrite" field below the review output.
- Add `backend/tests/test_score_draft.py` covering the deterministic-only path (no key) and the request/response shape.

### Gate
PR6 green (`promptcheck.score_quality`) ; `reviewer.py` importable; pytest green.

### Acceptance
- `python -m pytest backend/tests/test_score_draft.py -q` passes, asserting `POST /score-draft` with no API key returns a deterministic score + check map and a null/omitted AI block without error.
- TestClient `POST /score-draft` with sample text returns a numeric deterministic score and a `suggested_rewrite` field.
- `cd frontend && npm run build` succeeds; pasting a prompt and clicking Score renders score + suggestions.
- `gh issue close 17`; shows `CLOSED`.

### Handoff
Final PR - users can score a draft prompt before running it; all 17 issues resolved.

---

## 4. After the run (ignored by parser)

- Verify every issue closed: `gh issue list --state open` should return 0 (or only items filed after this plan).
- Confirm green flags: `.orchestrator/flags/greenflagpr0.md` .. `greenflagpr14.md` all read `STATUS: GREEN`.
- Full regression: `python -m pytest backend/tests -q` and `cd frontend && npm run build`.
- Smoke the app: `make start`, then load the dashboard, the new Timeline, the Stats "API Usage & Cost" section, and the Advisor draft-scorer.
- If any PR landed uncommitted (acceptEdits + a missing allow-list entry), finalize manually: review `git status`, commit on the build branch, then safe-push (fetch + ancestor-check vs `origin/master`, fast-forward only).
- Open a single PR from the build branch to `master` summarizing the 15 PRs and linking the 17 closed issues.
