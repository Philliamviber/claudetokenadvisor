# ClaudeTokenAdvisor

A local web dashboard that turns your Claude Code transcript files into clear,
actionable token-usage insights — so you can see exactly where your credits go
and how to prompt smarter.

**Stack:** Python (FastAPI) + SQLite + React/Vite/Recharts

> **Privacy note:** everything runs on your own machine. The only outbound call
> is the optional AI review, sent to Anthropic (the same trust level as Claude
> Code itself). `advisor.db` is gitignored and never leaves your machine.

---

## What it does

ClaudeTokenAdvisor reads the JSONL session transcripts that Claude Code writes
to `~/.claude/projects/` and gives you:

- **Dashboard** — active 5-hour usage window with token burn-down progress bar,
  reset countdown, and weekly usage broken out by model toward estimated caps
- **Sessions** — every Claude Code CLI session (one per `.jsonl` file), sortable
  by date, working directory, branch, or token count; click any row to see its prompts
- **Prompts** — filterable list of every prompt you've sent, with token totals,
  notional cost, and AI score (if you've run one); click any row to drill in
- **Prompt detail** — full breakdown: your prompt text, per-assistant-turn token
  counts, subagent rollup, and a line-by-line cost formula
- **AI advisory review** — on-demand: click "Review (Sonnet)" or "Deep Review
  (Opus)" and the app calls the Anthropic API to score your prompt 1–10 with
  concrete rewrite suggestions, model-choice tips, and cache-efficiency advice;
  results are stored in SQLite so they don't re-run on every load
- **Stats** — line chart (tokens over time), bar chart (top-20 most expensive
  prompts), and donut chart (input / output / cache-read / cache-write split)
- **CSV export** — download windows, sessions, prompts, cost aggregates, recommendations, or risk history
- **Advisor** — deterministic recommendation feed: context bloat, runaway detection, weekly burn forecast, budget rules
- **Cost aggregates** — cost ranked by repo / git branch / task type (last N days)

> **Cost figures are notional.** If you are on a Pro or Max subscription you are
> not billed per token. The dollar amounts shown are what the equivalent usage
> would cost on the pay-as-you-go API. They are useful for spotting waste, not
> for reconciling a bill.

---

## Prerequisites

| Tool | Version |
|------|---------|
| Python | 3.11+ |
| Node.js | 18+ |
| Claude Code | any (provides the transcript files) |
| Anthropic API key | optional — only needed for AI review |

The backend also requires a Python virtual environment with the packages in
`requirements.txt`. The frontend requires npm (comes with Node.js).

---

## Quick start

All commands run from the **repo root** (`C:\Data\repo\claudetokenadvisor` on
Windows). Do not `cd` into `backend/` before running uvicorn — the module path
`backend.api:app` only works from the root.

### 1. Configure

```powershell
Copy-Item .env.example .env
# Open .env and set ANTHROPIC_API_KEY if you want AI review.
# Everything else has a working default.
```

### 2. Set up Python and install dependencies

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Start the backend

```powershell
# Using make (if you have it):
make start

# Or directly:
uvicorn backend.api:app --reload --port 8000
```

On first startup the server automatically parses all your Claude Code transcripts
and builds the database. You will see log lines like
`Parsed N events from <file>.jsonl` in the terminal.

### 4. Start the frontend (new terminal, same repo root)

```powershell
# First time only — install Node dependencies:
make frontend-install
# or: cd frontend && npm install

# Start the dev server:
make frontend-dev
# or: cd frontend && npm run dev
```

Open **http://localhost:5173** in your browser.

> **Note on CORS:** the frontend calls the backend directly at
> `http://localhost:8000`. Both processes must be running. The Vite dev server
> does not currently proxy `/api` requests — if you change the backend port you
> also need to update `frontend/src/api.ts`.

---

## Makefile targets

Run all targets from the repo root.

| Target | What it does |
|--------|-------------|
| `make start` | Start the FastAPI backend on port 8000 |
| `make backend` | Same as `start` |
| `make dev` | Same as `start` |
| `make install` | `pip install -r requirements.txt` |
| `make frontend-install` | `npm install` in `frontend/` |
| `make frontend-dev` | Start the Vite dev server |
| `make frontend-build` | Build the frontend for production into `frontend/dist/` |
| `make ingest` | Re-parse transcripts and rebuild the DB without starting the server |

---

## Configuration

Copy `.env.example` to `.env` and edit it. The `.env` file is gitignored.

| Variable | Default | Description |
|----------|---------|-------------|
| `CLAUDE_DATA_DIR` | `~/.claude` | Directory where Claude Code writes transcripts. Override if your Claude data lives elsewhere. |
| `ANTHROPIC_API_KEY` | *(none)* | Required only for the AI review feature. Leave blank to disable review. This must be a **pay-as-you-go API key**, not your Pro/Max subscription. |
| `DATABASE_PATH` | `./advisor.db` | Not currently read from the environment — the DB is always created at `advisor.db` in the repo root. This variable is reserved for a future config option. |
| `PLAN_TIER` | `auto` | Override the auto-detected plan tier. Valid values: `default_claude_ai`, `claude_max_5x`, `claude_max_20x`. Leave as `auto` to detect from `~/.claude.json`. |

Settings can also be changed at runtime via the **Settings page** in the UI
(the "Save Settings" button updates the running server's in-memory config). Those
changes do not persist across server restarts — set env vars in `.env` for
permanent config.

---

## Architecture

```
~/.claude/projects/**/*.jsonl
         |
         v
   backend/parser.py        — walks JSONL files, emits normalized events
         |
         v
   backend/sessions.py      — groups events into prompts, sessions, 5-hour windows
         |
         v
   advisor.db (SQLite)      — events, prompts, sessions, windows, reviews
         |
         v
   backend/api.py           — FastAPI (port 8000)
         |
         v
   frontend/ (port 5173)    — React + Vite + Recharts
```

### Backend modules

| File | Role |
|------|------|
| `backend/parser.py` | Walks `CLAUDE_DATA_DIR/projects/**/*.jsonl` including subagent files; parses line-by-line; skips malformed lines; append-aware (tracks file offsets so re-ingest only reads new lines) |
| `backend/sessions.py` | Groups events into prompts (1 user message + all assistant turns until the next user message), CC sessions (per `session_id`), and 5-hour rolling windows; rolls subagent tokens into the parent prompt |
| `backend/pricing.py` | Computes notional cost per assistant turn using rates from `pricing.json`; returns `None` and logs a warning once for unknown model IDs |
| `backend/limits.py` | Auto-detects plan tier from `~/.claude.json`; ships a caps table for known tiers; gracefully degrades when tier is unrecognized |
| `backend/reviewer.py` | Sends prompt text + token context to Claude via the Anthropic SDK; parses a structured JSON score; caches the static rubric with `cache_control: ephemeral`; stores results in SQLite |
| `backend/db.py` | SQLite schema and idempotent upserts; all upserts keyed on event `uuid` so re-ingest never double-counts |
| `backend/export.py` | CSV export for all scopes: windows, sessions, prompts, cost aggregates, recommendations, risk history |
| `backend/advisor.py` | Deterministic recommendation rules; recommendation feed persistence |
| `backend/risk.py` | Session risk score 0–100 (five weighted factors) |
| `backend/runaway.py` | Runaway / wasted-loop detection (error signatures + cost drift) |
| `backend/forecast.py` | Weekly burn forecast with per-model caps and time-to-threshold |
| `backend/classify.py` | Task-type classifier: branch prefix → prompt keywords → agent type |
| `backend/budgets.py` | Budget rule evaluation against current spend |
| `backend/model_rec.py` | Recommended vs actual model per task type |
| `backend/agents.py` | Subagent ROI ranking |
| `backend/api.py` | FastAPI routes and startup ingest trigger |
| `backend/config.py` | Reads env vars; singleton `Settings` object; loads `pricing.json` |

### Frontend pages

| Route | Page |
|-------|------|
| `/` | Dashboard — active window card + weekly model table |
| `/sessions` | Sessions — sortable table of all CC sessions |
| `/prompts` | PromptList — filterable table of all prompts; hide-text toggle; amber badge for unknown models |
| `/prompts/:id` | PromptDetail — prompt text, per-turn usage, cost breakdown, AI review; amber badge for unknown models |
| `/stats` | Stats — line / bar / donut charts |
| `/advisor` | Advisor — recommendation feed, export buttons, weekly forecast, cost charts |
| `/settings` | SettingsPage — data dir, tier, caps, API key, pricing table |

---

## API routes

The backend runs at `http://localhost:8000`. All routes return JSON unless noted.

| Method | Route | Description |
|--------|-------|-------------|
| `GET` | `/windows` | All 5-hour usage windows, newest first |
| `GET` | `/sessions` | All Claude Code sessions, newest first |
| `GET` | `/prompts` | All prompts; optional `?window_id=` or `?session_id=` filter |
| `GET` | `/prompts/{id}` | Full prompt detail: turns, cost breakdown, cached review |
| `POST` | `/prompts/{id}/review` | Run (or refresh) AI review; optional `?model=` param |
| `GET` | `/stats` | Chart data: tokens over time, cost per prompt, token split; optional `?window_id=` |
| `GET` | `/usage/current` | Active window burn-down, reset countdown, weekly per-model totals |
| `GET` | `/settings` | Current configuration (API key value is never returned) |
| `PUT` | `/settings` | Update in-memory settings |
| `GET` | `/export.csv` | CSV download; `?scope=windows\|sessions\|prompts\|cost_by_repo\|cost_by_branch\|cost_by_task\|recommendations\|risk_history`; optional `days=` and filter params |
| `GET` | `/recommendations/feed` | Advisor recommendation feed; optional `window_hours=`, `session_id=`, `include_acknowledged=` |
| `POST` | `/recommendations/{id}/acknowledge` | Dismiss a recommendation from the feed |
| `GET` | `/forecast/weekly` | Weekly burn forecast per model with projected % and time-to-cap thresholds |
| `GET` | `/sessions/{id}/risk` | Session risk score 0–100 (context + fan-out + errors + cost drift) |
| `GET` | `/sessions/{id}/runaway` | Runaway / wasted-loop detection |
| `GET` | `/cost/by-repo` | Notional cost ranked by repo; `?days=7` |
| `GET` | `/cost/by-branch` | Notional cost ranked by git branch; `?days=7` |
| `GET` | `/cost/by-task` | Notional cost ranked by task type; `?days=7` |
| `GET` | `/agents/ranking` | Subagent sessions ranked by cost; `?days=7` |
| `GET` | `/model-recommendations/by-task` | Recommended vs actual model per task type |
| `GET\|POST\|PUT\|DELETE` | `/budget-rules` | Budget rule CRUD and status evaluation |
| `POST` | `/ingest` | Re-trigger a full parse + rebuild |
| `GET` | `/health` | `{"status": "ok"}` |

Interactive API docs (auto-generated by FastAPI): `http://localhost:8000/docs`

---

## Pricing and cost notes

Rates are stored in `pricing.json` at the repo root and can be edited directly.
The formula per assistant turn is:

```
cost = (input_tokens            × input_rate
      + output_tokens           × output_rate
      + cache_read_input_tokens × cache_read_rate
      + ephemeral_5m_tokens     × cache_write_5m_rate
      + ephemeral_1h_tokens     × cache_write_1h_rate) / 1,000,000
```

Models not in `pricing.json` are flagged in the UI as "Unknown model — cost
cannot be computed" and stored with `NULL` cost rather than `$0.00`.

---

## AI review

Each review is a real API call against your pay-as-you-go Anthropic API key.
The rubric system prompt is cached with `cache_control: ephemeral` to reduce
cost on repeated calls.

| Button | Model | Typical cost per review |
|--------|-------|------------------------|
| Review (Sonnet) | `claude-sonnet-4-6` | ~$0.01–0.02 |
| Deep Review (Opus) | `claude-opus-4-8` | ~$0.02–0.05 |

Reviews are cached in `advisor.db`. Clicking the button again overwrites the
cached result.

Prompts with empty text cannot be reviewed and return a 422 error. Long prompts
are truncated to 8,000 characters before being sent for review.

---

## 5-hour usage windows explained

Claude Code enforces a rolling 5-hour usage window. ClaudeTokenAdvisor
reconstructs these windows from your transcript timestamps using this rule: a
new window starts when the gap between consecutive prompts exceeds 5 hours, or
when the current window has already run for 5 hours. The window totals and
reset countdown shown on the Dashboard are derived from this local
reconstruction — they may differ slightly from what the VSCode extension shows,
which uses server-side data.

---

## Plan tier and caps

The app reads your tier from `~/.claude.json` automatically. If it cannot detect
your tier, it falls back to `default_claude_ai` (Claude Pro defaults). Known
tiers and their approximate caps:

| Tier key | Label | 5h window cap | Sonnet weekly cap |
|----------|-------|---------------|-------------------|
| `default_claude_ai` | Claude Pro | 2M tokens | 5M tokens |
| `claude_max_5x` | Claude Max 5x | 10M tokens | 25M tokens |
| `claude_max_20x` | Claude Max 20x | 40M tokens | 100M tokens |

These caps are approximate estimates — Anthropic does not publish exact numeric
limits. Edit them in **Settings** or set `PLAN_TIER` in `.env` to override.

---

## Advisor — recommendation engine

The Advisor runs **deterministic rules** against your local transcript data.
No external AI service is called. All data stays on your machine.

### Recommendation types

| Type | Severity | Trigger |
|------|----------|---------|
| `context_too_large` | critical | Peak context ≥ 180 k tokens — run `/clear` |
| `context_approaching_limit` | warning | Peak context ≥ 150 k tokens — run `/compact` |
| `compact_recommended` | warning | Context ≥ 100 k + session cost rising |
| `session_risk_score` | varies | Weighted risk score (0–100) reaches Medium (≥ 25) or above |
| `weekly_burn_forecast` | warning/critical | Projected weekly usage ≥ 80 % of cap at current rate |
| `runaway_error_loop` | critical | ≥ 3 distinct error signatures with no file changes |
| `runaway_cost_drift` | warning | $2+ spent since last file change with ≥ 20 events |
| `budget_exceeded` | warning | A configured budget rule cap is breached |

### Session risk score

The risk score combines five weighted factors (total = 100 pts):

| Factor | Weight | Signals |
|--------|--------|---------|
| `context_tokens` | 30 | Peak context size |
| `subagent_fanout` | 25 | Max concurrent subagents |
| `repeated_errors` | 20 | Distinct error signatures |
| `cost_since_last_change` | 15 | Cost accumulated with no file writes |
| `weekly_usage_pct` | 10 | Worst weekly % across all models |

Levels: **Low** (0–24), **Medium** (25–49), **High** (50–74), **Critical** (75–100).

### Advisor caveats

- **Advisory only.** The app cannot stop a live Claude Code session. Take the suggested action yourself.
- **Notional cost only.** Pro/Max users pay a flat subscription — dollar figures are reference prices, not bills.
- **Context tokens are estimates.** True context includes system prompt + tool definitions not visible in transcripts.
- **Caps are approximate.** Anthropic does not publish exact per-tier token limits.
- **Partial signals.** The risk score reaches its full range only when all five factors are available (PR17+ only).
- **Unknown models.** If a model ID is missing from `pricing.json`, cost is `NULL` and an amber badge is shown.

### CSV export scopes

All scopes are available from the **Advisor** page or directly from the API:

| Scope param | File | Contents |
|-------------|------|---------|
| `windows` | `windows.csv` | 5-hour usage window aggregates |
| `sessions` | `sessions.csv` | Per-session token totals |
| `prompts` | `prompts.csv` | Per-prompt token totals and review scores |
| `cost_by_repo` | `cost_by_repo_7d.csv` | Cost ranked by repo (last N days) |
| `cost_by_branch` | `cost_by_branch_7d.csv` | Cost ranked by git branch (last N days) |
| `cost_by_task` | `cost_by_task_7d.csv` | Cost ranked by task type (last N days) |
| `recommendations` | `recommendations.csv` | All advisor recommendations |
| `risk_history` | `risk_history.csv` | Session risk score history |

---

## Current state and known limitations

**What works:**

- Full backend: JSONL parsing (append-aware), session/prompt/window grouping,
  notional cost computation, plan tier detection, AI review, CSV export, all API routes
- Full frontend: all six pages with live data, Recharts graphs, AI review UI,
  settings form with API key input

**Known limitations:**

- **Settings do not persist across restarts.** Changes made via the UI are
  in-memory only. Use `.env` for permanent configuration.
- **No live sync.** Transcripts are only re-read on server startup or when you
  click "Refresh / Re-ingest" on the Dashboard. Prompts sent while the app is
  open will not appear until the next ingest.
- **No Vite proxy.** The frontend calls `http://localhost:8000` directly. If you
  run the backend on a different port, update `frontend/src/api.ts`.
- **No tests yet.** Parser correctness, cost formula accuracy, and 5-hour window
  boundary logic have no automated test coverage.
- **Plan caps are estimates.** Anthropic does not publish exact per-tier token
  limits. The shipped defaults are best-known approximations.
- **Unknown model rows show an amber badge.** Rows where the model ID is not in `pricing.json` display an amber `?` badge in the prompt list and a banner in the prompt detail cost breakdown. Cost is shown as `—` (not `$0.00`) so it is not mistaken for free. Update `pricing.json` to add new model IDs and rates.
- **No LICENSE file.** This repository does not currently include a license.
