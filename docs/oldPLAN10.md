# ClaudeTokenAdvisor — Orchestration & Build Plan

> **Status:** PLANNING (tech-lead). This file is the source of truth for any agent
> continuing this work. It is written to be self-contained — an agent that reads only
> this file should understand the goal, the data, the architecture, and the next steps.
> Repo home: `C:\Data\repo\claudetokenadvisor`. Last updated 2026-06-21.

---

## Context — why this project exists

The user runs Claude Code heavily (often multiple concurrent sessions) and wants visibility
into **how their prompts consume tokens/credits and how to write them better**. The goal is
an **interactive local web app** where the user can:

1. Browse every Claude Code chat/prompt they've made, organized by **usage session**.
2. Drill into any single prompt and see **exact token usage and computed cost**.
3. Get an **AI advisory review** per prompt: a **prompting score 1–10** (1 = wasteful/poorly
   designed, 10 = near-perfect), plus concrete suggestions, syntax hints, and "how to use
   Claude Code better" tips.
4. See **statistics and graphs** when drilling down, and follow the **progress of a session's
   usage over time** (timestamped/dated, latest session easy to find).
5. Break all chats down by **usage-session timers** (the rolling 5-hour Claude Code window).

### The key feasibility finding (decided)
The three data-source ideas in the original request resolve as follows:

| Proposed source | Verdict | Why |
|---|---|---|
| 1. Query the Claude API for usage | ❌ Not for per-prompt history | The API has no "get my past requests" endpoint. The **Admin Usage & Cost API** exists but is **org-level, aggregated into time buckets, requires an admin key** — useful only as an optional cross-check total, not per-prompt. The **token-counting endpoint** (`/v1/messages/count_tokens`) only estimates tokens for a *given* input you supply — good for "what-if" re-estimates, not history. |
| 2. Scan VSCode info | ❌ Redundant | The VSCode/Claude Code UI just renders what the local transcript files already contain. No separate clean API. |
| 3. Account-specific accuracy | ✅ **This is the real source** | Claude Code writes **complete per-session JSONL transcripts to disk**, including exact per-turn token counts. This is the gold source and is what the build is based on. |

**Decision: parse the local Claude Code transcript JSONL files.** This gives exact,
account-accurate, per-prompt token usage with zero API cost. (This is the same approach the
popular `ccusage` tool uses — worth referencing for validation, not as a dependency.)

---

## The data source — confirmed schema (verified on this machine)

**Location:** `C:\Users\pstib\.claude\projects\<encoded-cwd>\<session-uuid>.jsonl`
- Each working directory becomes a folder, e.g. `C--Users-pstib` (the cwd with `:`/`\`/`/`
  replaced by `-`).
- Each Claude Code session is one `<session-uuid>.jsonl` file.
- Subagent traces live in `…/<session-uuid>/subagents/agent-<id>.jsonl`.

**File format:** newline-delimited JSON (JSONL); one event object per line.

**Assistant-event line — confirmed top-level keys:**
`parentUuid, isSidechain, message, requestId, type, uuid, timestamp, userType, entrypoint, cwd, sessionId, version, gitBranch`

- `type`: `"assistant"` | `"user"` | (system/summary variants)
- `timestamp`: ISO-8601 UTC, e.g. `2026-06-16T11:40:01.252Z`
- `sessionId`, `cwd`, `gitBranch`, `version` (Claude Code version), `entrypoint`
- `isSidechain`: `true` for subagent turns
- `message.model`: e.g. `claude-opus-4-8`
- `message.usage` (confirmed shape):
  ```json
  {
    "input_tokens": 5282,
    "cache_creation_input_tokens": 2984,
    "cache_read_input_tokens": 13125,
    "output_tokens": 277,
    "server_tool_use": { "web_search_requests": 0, "web_fetch_requests": 0 },
    "service_tier": "standard",
    "cache_creation": { "ephemeral_1h_input_tokens": 2984, "ephemeral_5m_input_tokens": 0 },
    "speed": "standard",
    "iterations": [ { … per-iteration usage … } ]
  }
  ```
- `user`-type lines carry the human prompt in `message.content` (string or block array).

**Definition of a "prompt"/"chat turn" for the UI:** one user message + all assistant turns
(including tool calls and sub-iterations) up to the next user message. Token usage for a prompt
= sum of the `usage` of all assistant events in that span. Subagent (`isSidechain`/`subagents/`)
usage rolls up into the parent prompt that spawned it.

---

## Cost / credit accounting (pricing as of 2026-06, from claude-api reference)

Per **1M tokens**:

| Model | Input | Output | Cache write 5m (1.25×in) | Cache write 1h (2×in) | Cache read (0.1×in) |
|---|---|---|---|---|---|
| `claude-opus-4-8` | $5.00 | $25.00 | $6.25 | $10.00 | $0.50 |
| `claude-sonnet-4-6` | $3.00 | $15.00 | $3.75 | $6.00 | $0.30 |
| `claude-haiku-4-5` | $1.00 | $5.00 | $1.25 | $2.00 | $0.10 |
| `claude-fable-5` | $10.00 | $50.00 | $12.50 | $20.00 | $1.00 |

**Per-turn cost formula** (dollars):
```
cost = (input_tokens            * input_rate
      + output_tokens           * output_rate
      + cache_read_input_tokens * read_rate
      + ephemeral_5m_input_tokens * write5m_rate
      + ephemeral_1h_input_tokens * write1h_rate) / 1_000_000
```
Keep the rate table in a single config file (`pricing.json`) so it is trivially updatable;
**read model IDs from the data, never hard-code a single model.** Flag unknown model IDs in the
UI rather than silently costing them at $0.

> ✅ **DECIDED: user is on a Claude Pro/Max *subscription*.** They are NOT billed per token, so
> dollar figures are **notional** ("what this would cost on the API"). The **primary lens is the
> rolling 5-hour usage window + weekly limits** — surface window burn-down prominently. Still show
> computed-equivalent cost as a secondary metric (useful for spotting waste), but headline the
> token totals and how close each window is to a limit.

---

## "Usage sessions" / usage-session timers (decided definition)

Two distinct groupings — the app supports both:

1. **Claude Code session** = one `<session-uuid>.jsonl` file (one continuous CLI session). Has a
   start time (first event) and end time (last event), a cwd, a git branch.
2. **Usage window (the "timer")** = the **rolling 5-hour window** Claude Code uses for rate
   limiting. A window opens at the first activity after a quiet period and runs 5 hours; all
   turns whose timestamp falls in that span belong to the window. (This is the `ccusage blocks`
   concept.) This is the primary lens for "how much have I burned in this timer / how close am I
   to a limit," and the request to "break all chats down by usage session timers."

The UI's home view defaults to the **latest window first** (easy to find the most recent
session), with a clear date/time header on each.

---

## Requirements (reviewed by requirements-analyst — acceptance-criteria backed)

Full functional requirements are written as Given/When/Then user stories across: ingestion/parsing
(idempotent, append-aware, skip-malformed-lines), session & 5-hour-window grouping, weekly per-model
grouping, the Accounts-and-usage parity view, per-prompt drill-down + notional cost, AI advisory/scoring
(on-demand + batch), graphs, and latest-first navigation/search. Non-functional: local-only/privacy,
idempotent re-ingest, responsive with 500+ files / 100k+ lines, exact token accuracy (cross-check vs
`ccusage`). Implementer should treat each story's acceptance criteria as the test checklist.

### Accounts-and-usage parity + the plan-limits gap (FIRST-CLASS FEATURE)
The user explicitly wants depth matching the VSCode extension's **"Accounts and usage"** panel:
current 5-hour-window usage %, time-to-reset, weekly usage per model toward caps.

**Hard constraint:** transcripts contain exact token counts but **no plan limits**, and the live
utilization %/reset values shown by VSCode are computed **server-side and not persisted locally**
(confirmed — see findings below). So the app reconstructs windows from transcripts and supplies caps
itself, via a 3-layer strategy:
- **Layer 1 — auto-detect tier:** read `~/.claude.json → oauthAccount.organizationRateLimitTier`
  (value here: `default_claude_ai`) + subscription metadata; map tier → known caps. Surface for confirmation.
- **Layer 2 — user-configured:** settings page with a shipped per-tier caps table, fully overridable.
- **Layer 3 — graceful degradation:** if caps unknown, still show absolute token totals + live
  window/weekly reset countdowns; replace %-bars with a "configure plan tier" placeholder.

### Local plan-data findings (OQ-3 — investigated, read-only)
`~/.claude/` contains: `projects/` (the transcripts — sole usage source), plus `.claude.json`,
`settings.json`, `settings.local.json`, `history.jsonl`, `cache/`, `sessions/`, `agents/`, `plugins/`.
- **`~/.claude.json`** holds tier/subscription hints (above) but **no numeric caps and no live
  utilization/reset counters** → confirms Layer-1 gives tier only; %-math must be app-derived.
- **`cachedExtraUsageDisabledReason: "out_of_credits"`** → the user's extra/pay-as-you-go usage may be
  out of credits; the AI-review feature needs a funded pay-as-you-go API key to work end-to-end.
- `projects/.../lastModelUsage` exists per project (minor signal, not authoritative).

### Resolved defaults (locked to avoid blocking the build)
- **Data path:** make `~/.claude` configurable (env/setting), default to the detected user dir (OQ-4).
- **Plan-limit maintenance:** ship a defaults table + auto-detect tier + always user-editable (OQ-1/2).
- **Subagent attribution:** roll subagent tokens into the parent prompt total AND show them broken out
  as a separate line item (OQ-8).
- **Long/empty prompts:** show a token estimate + cost warning before any AI review; allow opt-in
  truncation; handle empty user text gracefully (OQ-6).
- **Export:** design the data model so session/prompt/score summaries can export to CSV (include a
  simple CSV export; defer PDF) (OQ-7).

### Still needs user input (non-blocking; sensible defaults applied above)
- Exact numeric 5-hour / weekly caps for the user's tier (Anthropic doesn't publish these prominently);
  app will use best-known defaults until the user confirms/edits. (OQ-2)
- Confirmation that a **funded API key** will be available for AI-review testing. (OQ-5)

---

## Recommended architecture

A local, single-user desktop-style web app. **Stack DECIDED: Python + React** (option 1 below):

- **Backend:** Python + **FastAPI**. Rationale: best-in-class Anthropic SDK, trivial JSONL
  parsing, easy for the user (newer dev) to read. Alternative considered: Node (matches
  `ccusage`) — viable but Python keeps the AI-review code and the SDK in one language.
- **Storage / index:** **SQLite** (`advisor.db`). Parse JSONL → normalized rows → SQLite so the
  UI can query/sort/aggregate fast and reviews/scores persist (don't re-run AI on every load).
- **Frontend:** **React + Vite**, charts via **Recharts** (line: tokens-over-time within a
  window; bar: cost per prompt; donut: input/output/cache-read/cache-write split).
- **AI review (DECIDED — on-demand, tiered):** Anthropic Python SDK.
  - ⚠️ **Needs a separate pay-as-you-go API key.** The user's Pro/Max subscription does NOT cover
    programmatic API calls, so review calls cost real (tiny) dollars. Surface this in setup; make
    review **opt-in / on-demand** (run when the user clicks into a prompt or hits "review").
  - **Default model: `claude-sonnet-4-6`** — best quality/cost balance (~$0.012/review).
  - **"Deep review" button: `claude-opus-4-8`** — for prompts worth optimizing (~$0.02, better nuance).
  - **`claude-haiku-4-5`** — optional auto-score-everything mode (cheapest).
  - **Batch API (50% off)** — for back-scoring the whole prompt history in bulk.
  - Cache the static rubric with `cache_control`; use **structured output** for parseable results.

### Proposed module layout
```
claudetokenadvisor/
  backend/
    parser.py        # walk configurable .claude/projects, parse JSONL → events (append-aware, skip-malformed)
    sessions.py      # group events into prompts, CC-sessions, 5h windows, weekly per-model buckets
    pricing.py       # notional cost computation, per-model rates loaded from pricing.json
    limits.py        # Layer1 auto-detect tier from ~/.claude.json; shipped caps table; user overrides
    reviewer.py      # AI advisory: score 1-10 + suggestions; Sonnet default / Opus deep / Haiku auto / Batch
    db.py            # SQLite schema + upserts (idempotent re-ingest, keyed on uuid/requestId)
    export.py        # CSV export of session/prompt/score summaries
    api.py           # FastAPI routes
    config.py        # data path, plan tier, caps, pricing, API key (settings)
    requirements.txt # pinned Python deps
  frontend/          # React + Vite + Recharts (dashboard, sessions, window view, prompt detail, settings)
    vite.config.ts   # proxy /api → http://localhost:8000 (avoids CORS)
  PLAN.md            # this file — the orchestration source of truth
  pricing.json       # editable per-model rate table (dollars per 1M tokens)
  .env.example       # template for user's .env (never commit .env)
  advisor.db         # generated, gitignored
```

### `pricing.json` canonical structure
```json
{
  "version": "2026-06",
  "models": {
    "claude-opus-4-8":   { "input": 5.00, "output": 25.00, "cache_write_5m": 6.25,  "cache_write_1h": 10.00, "cache_read": 0.50 },
    "claude-sonnet-4-6": { "input": 3.00, "output": 15.00, "cache_write_5m": 3.75,  "cache_write_1h":  6.00, "cache_read": 0.30 },
    "claude-haiku-4-5":  { "input": 1.00, "output":  5.00, "cache_write_5m": 1.25,  "cache_write_1h":  2.00, "cache_read": 0.10 },
    "claude-fable-5":    { "input": 10.00,"output": 50.00, "cache_write_5m": 12.50, "cache_write_1h": 20.00, "cache_read": 1.00 }
  }
}
```
Unknown model IDs (not in this table) must be surfaced in the UI with an **orange warning badge** and computed at $0 — never silently zeroed without visual indication.

### SQLite schema sketch (for `db.py`)
```sql
-- one row per assistant turn parsed from JSONL
CREATE TABLE events (
  uuid TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  request_id TEXT,
  timestamp TEXT NOT NULL,          -- ISO-8601 UTC
  model TEXT NOT NULL,
  is_sidechain INTEGER DEFAULT 0,   -- 1 = subagent turn
  parent_uuid TEXT,
  input_tokens INTEGER DEFAULT 0,
  output_tokens INTEGER DEFAULT 0,
  cache_read_tokens INTEGER DEFAULT 0,
  cache_write_5m_tokens INTEGER DEFAULT 0,
  cache_write_1h_tokens INTEGER DEFAULT 0,
  notional_cost_usd REAL,
  cwd TEXT, git_branch TEXT, cc_version TEXT
);

-- grouped user-message + all assistant spans up to the next user message
CREATE TABLE prompts (
  id TEXT PRIMARY KEY,              -- deterministic hash: session_id + first_user_uuid
  session_id TEXT NOT NULL,
  window_id TEXT NOT NULL,
  timestamp TEXT NOT NULL,
  user_text TEXT,                   -- may be blank (tool-only turns)
  total_input_tokens INTEGER,
  total_output_tokens INTEGER,
  total_cache_read_tokens INTEGER,
  total_cache_write_tokens INTEGER,
  notional_cost_usd REAL,
  model TEXT,
  has_subagents INTEGER DEFAULT 0
);

-- persisted AI advisory results (never re-run unless user explicitly refreshes)
CREATE TABLE reviews (
  prompt_id TEXT PRIMARY KEY,
  model_used TEXT, score INTEGER, verdict TEXT,
  cost_efficiency TEXT, issues TEXT,          -- JSON arrays as TEXT
  rewrite_suggestions TEXT, claude_code_tips TEXT, syntax_hints TEXT,
  reviewed_at TEXT, api_cost_usd REAL
);

-- computed 5-hour windows (rebuilt on each ingest)
CREATE TABLE windows (
  id TEXT PRIMARY KEY,             -- ISO timestamp of window start, URL-safe
  start_time TEXT NOT NULL,
  end_time TEXT,
  total_input_tokens INTEGER,
  total_output_tokens INTEGER,
  total_cache_read_tokens INTEGER,
  total_notional_cost_usd REAL
);

-- user-editable settings persisted between restarts
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
```

### Environment / `.env.example`
```
CLAUDE_DATA_DIR=C:\Users\pstib\.claude   # auto-detected; override if needed
ANTHROPIC_API_KEY=sk-ant-...             # required ONLY for AI review feature
DATABASE_PATH=./advisor.db
PLAN_TIER=default_claude_ai              # overrides auto-detect from ~/.claude.json
```

### Dev startup (document in README)
```powershell
# Backend
cd backend
python -m venv .venv && .venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn api:app --reload --port 8000

# Frontend (separate terminal)
cd frontend
npm install
npm run dev    # http://localhost:5173  (proxies /api → :8000)
```

### Core API routes (draft)
- `GET /windows` → list of 5h usage windows (newest first) w/ totals + token/cost rollups
- `GET /sessions` → list of CC sessions w/ start/end, cwd, branch, totals
- `GET /prompts?window=…|session=…` → prompt list (timestamp, model, tokens, cost, score)
- `GET /prompts/{id}` → full drill-down: raw user text, per-turn usage, subagent rollup,
  computed cost breakdown, AI review (score + suggestions + syntax tips)
- `POST /prompts/{id}/review` → run/refresh the AI advisory for one prompt
- `GET /stats?window=…` → aggregates for graphs (tokens over time, cost per prompt, cache hit %)
- `GET /usage/current` → Accounts-and-usage panel: active 5h window (tokens, % of cap if known,
  reset countdown) + weekly per-model totals/% + reset time (graceful when caps unknown)
- `GET/PUT /settings` → data path, plan tier + caps, pricing rates, API key presence
- `GET /export.csv?scope=…` → CSV export of session/prompt/score summaries

### The AI advisory (the "score 1–10" engine)
`reviewer.py` sends the user's prompt text (and lightweight context: model used, resulting token
spend, cache-hit ratio) to Claude with a fixed scoring rubric and **structured output**
(`output_config.format`) so results are machine-parseable. Returned object:
```json
{
  "score": 1-10,
  "verdict": "one-line summary",
  "cost_efficiency": "why it cost what it did; was it avoidable",
  "issues": ["..."],
  "rewrite_suggestions": ["concrete improved phrasings"],
  "claude_code_tips": ["e.g. use a subagent / clear context / cheaper model here"],
  "syntax_hints": ["..."]
}
```
Rubric should reward: clear scope, right model for the task, cache-friendly stable prefixes,
avoiding redundant context re-sends, using subagents/`/clear` appropriately. Penalize: vague
multi-intent prompts, expensive model for trivial work, context bloat, repeated large pastes.

---

## Plan gaps / recommendations (added 2026-06-21)

These are open questions or missing details that must be resolved before or during implementation.
Each is tagged with the phase where it matters most.

### 1. Ingest trigger strategy (Phase 3 / Phase 5) — DECIDE BEFORE BUILD
Three options:
- **A — on-startup scan (recommended):** parse all JSONL on server start; show ingest progress
  via a `/ingest/status` SSE or polling endpoint. Simple, no background process.
- **B — on-demand "Refresh" button:** user triggers a re-ingest from the UI. Lowest complexity.
- **C — filesystem watcher:** use `watchdog` (Python) to tail new events in near-real-time.
  Adds complexity; useful if the user leaves the app open while Claude Code runs.

**Recommendation:** ship A + B first (startup scan + manual refresh button). Add C in a later
iteration if real-time visibility is wanted.

### 2. SQLite async write safety (Phase 3) — must not be skipped
FastAPI's `async` endpoints + SQLite's default write lock = runtime errors under concurrent
requests. Use **`aiosqlite`** (async SQLite adapter) or call all DB writes in a thread pool
executor (`asyncio.to_thread`). Add `check_same_thread=False` if using the sync driver.

### 3. 5-hour window boundary algorithm (Phase 3) — needs explicit spec
The rolling window opens at the first event **after a quiet period of ≥5 hours**. Edge cases:
- Overnight gap (user sleeps) → new window opens on resume. ✅ Handled by the algorithm if
  "gap ≥ 5h → new window" is the rule.
- Sub-5h gap → same window continues. ✅
- Single prompt after a long break → its own tiny window. ✅

The implementer should write a unit test with synthetic timestamps crossing midnight to
validate. See Verification section for the test fixture requirement.

### 4. Prompt text + secrets exposure (Phase 2 — security-architect owns this)
The `user_text` column in the `prompts` table and the drill-down UI will display raw prompt
text, which may contain API keys, passwords, or PII the user accidentally pasted. Mitigations:
- Add a **"Hide prompt text"** toggle on the prompt detail view (collapses the raw text).
- Consider a regex-based auto-redaction pass for obvious secret patterns (`sk-ant-`, `ghp_`,
  `Bearer `, `password=`) before storing in the DB or sending to the AI reviewer.
- Warn in the README and Settings page that `advisor.db` contains full chat history.

### 5. Reviewer structured output format (Phase 4)
The `output_config.format` approach requires the Anthropic SDK v0.28+ and uses `tool_use` or
`json_schema` format. Verify the installed SDK version supports this. Fallback: ask Claude to
return JSON inside a code block and parse it. Prefer the native structured output path.

The rubric system prompt should be cached with `cache_control: {"type": "ephemeral"}` on the
**system** block (static rubric text). The variable part (user prompt + token context) goes in
the `user` block uncached. This maximizes cache savings across review calls.

### 6. Unknown models in the UI (Phase 3 / Phase 6)
When `pricing.py` encounters a model ID not in `pricing.json`, it must:
1. Log a warning to `stderr`.
2. Return `cost = 0.0` with a flag `{"unknown_model": true}`.
3. The frontend renders the prompt row with an **orange badge** ("Unknown model — cost unknown")
   and a link to the Settings page where the user can add the rate.

### 7. Large first-ingest UX (Phase 5 / Phase 6)
On a machine with 500+ JSONL files, startup ingest may take 5–30 seconds. The frontend should
show a loading state (`/ingest/status` poll or WebSocket) and display a progress counter
("Parsed 312 / 500 files") rather than a blank dashboard. A `GET /ingest/status` route
returning `{state, files_done, files_total, events_indexed}` covers this.

### 8. Vite → FastAPI proxy (Phase 6)
Add to `frontend/vite.config.ts`:
```ts
server: {
  proxy: {
    '/api': { target: 'http://localhost:8000', changeOrigin: true }
  }
}
```
All frontend fetch calls should use `/api/...` paths — never hardcode the port.

---

## Delegation plan (for the agent bench)

| Phase | Work | Suggested agent |
|---|---|---|
| 0 | Lock remaining open questions with the user | (main / tech-lead) |
| 1 | ✅ Testable requirements + acceptance criteria | `requirements-analyst` (done) |
| 2 | Data model + privacy review (transcripts contain prompt text & possibly secrets) | `security-architect` |
| 3 | Build `parser.py` + `sessions.py` + `pricing.py` + `db.py` + `limits.py` | `implementer` |
| 4 | Build `reviewer.py` (Anthropic SDK, structured output, caching) | `implementer` (consult claude-api skill) |
| 5 | Build FastAPI `api.py` + `config.py` + `export.py` | `implementer` |
| 6 | Build React/Vite/Recharts frontend | `implementer` |
| 7 | Tests: parser fixtures, cost math, window grouping | `test-engineer` |
| 8 | README + run instructions | `readme-specialist` |
| Drive | Sequence + integrate phases 3–6 end to end | `implementation-lead` |

---

## Privacy / safety notes (must carry forward)
- Transcripts contain **full prompt text and code**, and may contain **secrets** the user pasted.
  The DB and any AI-review calls re-expose this. Keep everything **local**; the only egress is the
  AI-review call to Anthropic (which the user already implicitly trusts via Claude Code). Make AI
  review **opt-in / on-demand** if the user prefers zero extra egress. Never commit `advisor.db`.
- Re-ingest must be **idempotent** (keyed on event `uuid`/`requestId`) so re-running the parser
  doesn't double-count.

---

## DECISIONS (locked with user 2026-06-19)
1. **Billing model:** Claude **Pro/Max subscription**. Cost is notional; the **5-hour usage
   window + weekly limits** are the primary lens. Show token totals + window burn-down first,
   computed-equivalent $ second.
2. **AI review:** **on-demand**, **default `claude-sonnet-4-6`**, **"Deep review" with
   `claude-opus-4-8`**, optional Haiku auto-mode, Batch API for history. Requires a separate
   pay-as-you-go API key (subscription does not cover API calls).
3. **Stack:** **Python (FastAPI) + SQLite + React/Vite/Recharts.**

## Next steps
- ✅ `requirements-analyst` review complete — folded into "Requirements" section above.
- ✅ Plan saved to repo `C:\Data\repo\claudetokenadvisor\PLAN.md`.
- Scaffold the directory tree + git init, then begin Phase 2 (security-architect) / Phase 3 (implementer).

## Verification (how we'll know it works)
- **Parser:** run against `C:\Users\pstib\.claude\projects\**`; assert it finds the known
  sessions and that summed tokens for a sample session match a manual `jq`/Python recount.
- **Cost math:** unit-test the per-turn formula against hand-computed values for each model.
- **Windows:** feed synthetic timestamps spanning >5h and assert correct window boundaries.
- **End-to-end:** launch FastAPI + frontend, confirm latest window shows first, drill into a
  prompt, see token breakdown + graphs + an AI score 1–10 with suggestions.
- **Cross-check (optional):** compare app's total tokens for a date range against `ccusage` and/or
  the Admin Usage API to validate accuracy.

---

## README draft (seed for `readme-specialist` — Phase 8)

> The README specialist should use this as a starting scaffold. Expand prose, add a real
> screenshot, and replace placeholder badges with generated shields.io badges once the stack
> is locked. This draft is intentionally complete so Phase 8 can be a polish pass, not a
> blank-page write.

```markdown
# ClaudeTokenAdvisor

> A local web dashboard that turns your Claude Code transcript files into clear, actionable
> token-usage insights — so you can see exactly where your credits go and how to prompt smarter.

![Python](https://img.shields.io/badge/Python-3.11+-blue)
![React](https://img.shields.io/badge/React-18-61DAFB)
![SQLite](https://img.shields.io/badge/Storage-SQLite-003B57)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

<!-- Screenshot placeholder: replace with actual app screenshot once built -->
<!-- ![Dashboard screenshot](docs/screenshot.png) -->

---

## What it does

ClaudeTokenAdvisor reads the JSONL session transcripts that Claude Code writes locally to
`~/.claude/projects/` and gives you:

- **Usage windows** — your rolling 5-hour Claude Code sessions, newest first, with token
  totals and notional API-equivalent cost
- **Prompt drill-down** — exact input / output / cache-read / cache-write token breakdown
  per prompt, including subagent usage rolled up into the parent
- **AI advisory scores** — on-demand: Claude reads your prompt and returns a score 1–10
  plus concrete rewrite suggestions, model-choice tips, and cache-efficiency advice
- **Accounts & usage parity** — mirrors the VSCode "Accounts and usage" panel: active
  window burn-down, weekly per-model totals, reset countdowns
- **CSV export** — download session or prompt summaries for your own analysis

> **Privacy note:** everything runs locally. The only network call is the optional AI
> review (sent to Anthropic, same trust level as Claude Code itself). `advisor.db` is
> gitignored and stays on your machine.

---

## Prerequisites

| Tool | Version |
|------|---------|
| Python | 3.11+ |
| Node.js | 18+ |
| Claude Code | any (provides the transcript files) |
| Anthropic API key | optional — only needed for AI review |

---

## Quick start

```powershell
# 1. Clone and enter the repo
git clone https://github.com/YOUR_USERNAME/claudetokenadvisor
cd claudetokenadvisor

# 2. Configure (copy the example and fill in your API key if you want AI review)
Copy-Item .env.example .env

# 3. Backend
cd backend
python -m venv .venv && .venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn api:app --reload --port 8000

# 4. Frontend (new terminal)
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173** — the app auto-ingests your transcript files on first load.

---

## Configuration

Edit `.env` (never commit this file):

| Variable | Default | Description |
|----------|---------|-------------|
| `CLAUDE_DATA_DIR` | `~/.claude` | Where Claude Code writes transcripts |
| `ANTHROPIC_API_KEY` | *(none)* | Needed for AI review; leave blank to disable |
| `DATABASE_PATH` | `./advisor.db` | SQLite file path |
| `PLAN_TIER` | auto-detected | Override tier: `pro`, `max_5x`, `default_claude_ai` |

Plan usage limits are estimated from your tier. Open **Settings → Plan limits** to adjust the
caps if the auto-detected values are wrong.

---

## Architecture

```
transcript JSONL files   →   parser.py   →   SQLite (advisor.db)
                                                     ↓
                                              FastAPI (port 8000)
                                                     ↓
                                           React + Vite (port 5173)
                                               Recharts graphs

Optional: AI review → Anthropic API (claude-sonnet-4-6 default)
```

**Backend modules:**

| File | Role |
|------|------|
| `parser.py` | Walks `~/.claude/projects/**/*.jsonl`, emits typed event objects |
| `sessions.py` | Groups events into prompts, CC sessions, 5-hour windows |
| `pricing.py` | Computes notional cost from `pricing.json` rate table |
| `limits.py` | Detects plan tier; holds cap defaults; respects user overrides |
| `reviewer.py` | Sends prompt + token context to Claude; parses structured score |
| `db.py` | SQLite schema, idempotent upserts keyed on event `uuid` |
| `api.py` | FastAPI routes (see PLAN.md for full route list) |
| `export.py` | CSV export |
| `config.py` | Reads `.env` + DB settings; single config object for all modules |

---

## Pricing & cost notes

Dollar figures shown are **notional** — they represent what the equivalent API usage would
cost, not what you're billed (you're on a subscription). They're useful for spotting
waste: a $0.80 prompt that could have been $0.04 with a better model choice is real signal.

Rates are in `pricing.json` and can be edited. Unknown models are flagged with an orange
badge rather than silently zeroed.

---

## AI review cost

Each AI review is a real API call against your **pay-as-you-go API key** (not your
subscription). Estimated costs per review:

| Model | Est. cost/review |
|-------|-----------------|
| `claude-sonnet-4-6` (default) | ~$0.01–0.02 |
| `claude-opus-4-8` (deep review) | ~$0.02–0.05 |
| `claude-haiku-4-5` (auto-score) | ~$0.001 |
| Batch API (history bulk) | 50% off the above |

Reviews are cached in `advisor.db` — Claude is not called again unless you click "Refresh".

---

## Known limitations

- **Plan caps are estimates.** Anthropic does not publish exact per-tier numeric limits.
  The app ships best-known defaults; edit them in Settings if yours differ.
- **No live sync.** The transcript files are only re-read on startup or when you click
  "Refresh". Active Claude Code sessions won't appear until the next refresh.
- **AI review requires a separate funded API key.** Your Pro/Max subscription does not
  cover programmatic API calls.
- **Windows are reconstructed locally.** The reset countdown may differ slightly from
  the VSCode extension, which uses server-side data.
```

