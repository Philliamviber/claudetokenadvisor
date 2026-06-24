# ClaudeTokenAdvisor

> Orchestration plan for `Build-AutomationRepo` (AutomationOrchestrator schema).
> This file is the machine-readable run sequence; the human design rationale,
> data schema, cost formulas, and decisions live in [PLAN.md](PLAN.md) — read that
> for context, this for the order of work. Each `## PR<N>` below becomes one fresh,
> isolated `claude -p` session with the repo as CWD, gated on a GREEN flag.
>
> Stack (decided): Python + FastAPI + SQLite backend, React + Vite + Recharts
> frontend. Data source: local Claude Code JSONL transcripts under
> `~/.claude/projects/`. See PLAN.md for the confirmed JSONL schema and pricing.

## PR0 — Backend scaffold, config, and pricing table

### Scope
- Make `backend/` an importable Python package (`__init__.py`) with a `backend/tests/` package alongside it.
- Pin `backend/requirements.txt`: `fastapi`, `uvicorn[standard]`, `aiosqlite`, `anthropic`, `pydantic`, `python-dotenv`, `pytest`.
- Write `backend/config.py`: load `.env` and expose a single settings object with `CLAUDE_DATA_DIR` (default detected `~/.claude`), `ANTHROPIC_API_KEY` (optional), `DATABASE_PATH` (default `./advisor.db`), `PLAN_TIER` (default `default_claude_ai`).
- Ensure `pricing.json` at repo root matches the canonical structure in PLAN.md (4 models, per-1M rates) and parses as valid JSON.
- Confirm `.env.example` lists all four config vars; never commit a real `.env`.

### Gate
Fresh repo working tree at the branch left by the initial scaffold; `backend/` exists.

### Acceptance
- `python -c "import backend.config as c; print(c.settings.DATABASE_PATH)"` runs and prints a default.
- `python -c "import json; json.load(open('pricing.json'))"` succeeds and contains `claude-opus-4-8`, `claude-sonnet-4-6`, `claude-haiku-4-5`, `claude-fable-5`.
- `backend/requirements.txt` is fully pinned and `.env` is gitignored.

### Handoff
All later modules import settings from `backend.config`; rates come from `pricing.json`.

## PR1 — JSONL transcript parser (parser.py)

### Scope
- Write `backend/parser.py` to walk `CLAUDE_DATA_DIR/projects/**/*.jsonl` (configurable) and emit typed event objects.
- Parse assistant-event lines into the confirmed fields: `uuid, parentUuid, sessionId, requestId, timestamp, model, isSidechain, cwd, gitBranch, version` and the full `message.usage` token breakdown (input, output, cache_read, ephemeral_5m, ephemeral_1h).
- Be append-aware and skip malformed lines without aborting the file (log + continue).
- Include subagent traces under `…/<session-uuid>/subagents/agent-*.jsonl`, tagged `is_sidechain=True`.

### Gate
`backend.config` importable (PR0 complete); a real `~/.claude/projects` tree is available for a smoke read.

### Acceptance
- `python -c "from backend.parser import parse_all; print(len(list(parse_all())))"` returns a positive count against the local transcripts.
- A deliberately malformed JSONL line is skipped, not fatal.
- Subagent lines are flagged `is_sidechain=True`.

### Handoff
Emits normalized event dicts/objects keyed on `uuid`; `db.py` (PR2) persists them.

## PR2 — SQLite store with idempotent upserts (db.py)

### Scope
- Write `backend/db.py` implementing the `events`, `prompts`, `reviews`, `windows`, `settings` tables from PLAN.md's schema sketch.
- Upserts keyed on event `uuid` (and prompt deterministic id) so re-ingest is idempotent and never double-counts.
- Use `aiosqlite` or wrap sync writes in `asyncio.to_thread`; set `check_same_thread=False` if sync. Enable WAL.

### Gate
`backend.parser` importable (PR1 complete).

### Acceptance
- Creating the schema twice is a no-op (no errors); tables exist.
- Ingesting the same event list twice yields the same row count (idempotency demonstrated).
- A `settings` get/set round-trips a value.

### Handoff
`db.py` exposes `init_db()`, `upsert_events()`, `get/set_setting()`; consumed by sessions/api.

## PR3 — Pricing / notional cost engine (pricing.py)

### Scope
- Write `backend/pricing.py` loading rates from `pricing.json` and computing per-turn notional cost via the PLAN.md formula (input + output + cache_read + ephemeral_5m + ephemeral_1h, each at its rate / 1e6).
- Read model IDs from the data — never hard-code. Unknown model → `cost=0.0` with `{"unknown_model": True}` and a stderr warning.

### Gate
`pricing.json` valid and present (PR0 complete).

### Acceptance
- Cost for a hand-computed sample turn matches the expected dollar value for each of the four models.
- An unknown model ID returns cost `0.0` and the `unknown_model` flag (not silently zeroed).

### Handoff
`compute_cost(usage, model)` used by `sessions.py` rollups and `api.py`.

## PR4 — Grouping: prompts, sessions, 5-hour windows, weekly buckets (sessions.py)

### Scope
- Write `backend/sessions.py` grouping events into: prompts (one user msg + all assistant turns to the next user msg), Claude Code sessions (per `sessionId`), rolling 5-hour usage windows, and weekly per-model buckets.
- 5-hour window rule: a new window opens on the first event after a gap ≥ 5h; sub-5h gaps continue the window. Subagent tokens roll up into the parent prompt total (and are retained as a separate line item).

### Gate
`backend.db` and `backend.pricing` importable (PR2, PR3 complete).

### Acceptance
- Synthetic timestamps spanning a >5h gap (incl. one crossing midnight) produce correct, non-overlapping window boundaries.
- A prompt's token total equals the sum of its assistant turns including rolled-up subagent usage.
- Weekly buckets group per model correctly.

### Handoff
`sessions.py` provides window/session/prompt rollups for the API; gating algorithm is unit-test covered in PR11.

## PR5 — Plan-tier limits (limits.py)

### Scope
- Write `backend/limits.py` implementing the 3-layer caps strategy from PLAN.md: Layer 1 auto-detect tier from `~/.claude.json → oauthAccount.organizationRateLimitTier`; Layer 2 a shipped per-tier caps table, fully user-overridable via the `settings` table; Layer 3 graceful degradation (absolute totals + reset countdowns, no %-bars) when caps are unknown.

### Gate
`backend.db` importable for persisted overrides (PR2 complete).

### Acceptance
- Tier auto-detect reads `~/.claude.json` and maps to a caps row (or returns "unknown" cleanly if absent).
- A user override in `settings` wins over the shipped default.
- With caps unknown, the API surface still returns absolute totals + reset times (no crash, no fake %).

### Handoff
`limits.py` feeds the `/usage/current` route's %-of-cap math (or its graceful fallback).

## PR6 — Privacy guards: secret redaction (redaction.py)

### Scope
- Write `backend/redaction.py`: regex auto-redaction for obvious secret patterns (`sk-ant-…`, `ghp_…`, `Bearer …`, `password=…`) applied before prompt text is sent to the AI reviewer.
- Surface a stored `has_redactions` signal so the UI "Hide prompt text" toggle and Settings/README warnings (PLAN.md gap #4) can reference it. Do NOT alter what is stored as the user's raw text in the DB beyond providing the redacted view for egress.

### Gate
`backend.db` importable (PR2 complete).

### Acceptance
- Each listed secret pattern is masked in the redacted output.
- Non-secret text passes through unchanged.
- The reviewer-bound text path uses the redacted form.

### Handoff
`redact(text)` is called by `reviewer.py` (PR7) on every outbound prompt.

## PR7 — AI advisory reviewer (reviewer.py)

### Scope
- Write `backend/reviewer.py` using the Anthropic Python SDK to score a prompt 1–10 with the fixed rubric and **structured output**, returning `{score, verdict, cost_efficiency, issues, rewrite_suggestions, claude_code_tips, syntax_hints}` (PLAN.md shape).
- On-demand/opt-in. Default model `claude-sonnet-4-6`; "deep review" `claude-opus-4-8`; optional Haiku auto-mode; Batch API path for bulk back-scoring. Cache the static rubric via `cache_control` on the system block. Persist results in `reviews` (never re-run unless refreshed). Redact via PR6 before sending.
- Consult the `claude-api` skill for current model IDs, structured-output format, and caching params.

### Gate
`backend.redaction`, `backend.db`, `backend.config` importable; `ANTHROPIC_API_KEY` may be absent (must degrade, not crash).

### Acceptance
- With no API key, the module imports and review is cleanly disabled (clear error surfaced, no crash).
- The returned object matches the documented structured shape and persists to `reviews`.
- A second review of the same prompt reads from cache/DB rather than re-calling the API.

### Handoff
`review_prompt(prompt_id, model=…)` exposed for the `POST /prompts/{id}/review` route.

## PR8 — FastAPI routes + CSV export (api.py, export.py)

### Scope
- Write `backend/api.py` with the draft routes from PLAN.md: `/windows`, `/sessions`, `/prompts`, `/prompts/{id}`, `POST /prompts/{id}/review`, `/stats`, `/usage/current`, `GET/PUT /settings`, `/export.csv`, plus `GET /ingest/status` for first-ingest progress.
- Ingest trigger: on-startup scan + a manual "Refresh" endpoint (PLAN.md gap #1 option A+B); filesystem watcher deferred.
- Write `backend/export.py` for CSV export of session/prompt/score summaries.

### Gate
`sessions`, `limits`, `reviewer`, `db` importable (PR4–PR7 complete).

### Acceptance
- `uvicorn backend.api:app` starts; `GET /windows` returns newest-first windows with token/cost rollups.
- `GET /usage/current` returns active-window + weekly data, degrading gracefully when caps unknown.
- `GET /export.csv` returns valid CSV; `GET /ingest/status` returns `{state, files_done, files_total, events_indexed}`.

### Handoff
API stable on port 8000; the frontend (PR9) consumes `/api/*` via the Vite proxy.

## PR9 — Frontend: React + Vite + Recharts (frontend/)

### Scope
- Build the `frontend/` React + Vite app: dashboard (latest window first), sessions list, window view, prompt drill-down (per-turn token breakdown + subagent rollup + notional cost + AI score), and a Settings page (data path, plan tier + caps, pricing rates, API-key presence).
- Recharts: line (tokens over time in a window), bar (cost per prompt), donut (input/output/cache-read/cache-write split). Orange badge for unknown models. "Hide prompt text" toggle (PR6 signal).
- `vite.config.ts` proxies `/api` → `http://localhost:8000`; all fetches use `/api/*` (never hard-code the port).

### Gate
API routes available (PR8 complete).

### Acceptance
- `npm install && npm run build` succeeds in `frontend/`.
- The dashboard renders the latest window first and drills into a prompt showing the token breakdown + score.
- All data calls go through the `/api` proxy; no hard-coded `:8000`.

### Handoff
Full stack runnable per PLAN.md "Dev startup"; tests follow in PR10.

## PR10 — Test suite (parser, cost math, window grouping)

### Scope
- Write `backend/tests/` pytest coverage: parser fixtures (incl. a malformed line + a subagent trace), per-model cost-math assertions against hand-computed values, and 5-hour window boundary tests with synthetic timestamps crossing midnight and a >5h gap.
- Add an idempotent re-ingest test (ingest twice → stable row counts).

### Gate
Backend modules importable (PR1–PR8 complete).

### Acceptance
- `python -m pytest backend/tests -q` passes.
- Coverage includes: malformed-line skip, subagent rollup, each model's cost, window boundaries, idempotent re-ingest.

### Handoff
Green test suite is the regression guard for any later change.

## PR11 — README polish

### Scope
- Expand the README draft seeded in PLAN.md into the final repo README: what-it-does, prerequisites, quick start (backend + frontend), configuration table, architecture diagram, pricing/cost notes, AI-review cost table, and known limitations.
- Replace placeholder badges with real shields.io badges; add a screenshot placeholder with instructions to drop in a real capture.

### Gate
App builds and runs end to end (PR9, PR10 complete).

### Acceptance
- README quick-start commands match the actual `backend/` + `frontend/` layout and run as written.
- Privacy note (local-only, `advisor.db` gitignored, opt-in AI egress) and known-limitations section are present.

### Handoff
Final PR — project documented and shippable.
