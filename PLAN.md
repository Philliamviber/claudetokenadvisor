# ClaudeTokenAdvisor — Orchestration & Build Plan

> **Status:** PLANNING (tech-lead). This file is the source of truth for any agent
> continuing this work. It is written to be self-contained — an agent that reads only
> this file should understand the goal, the data, the architecture, and the next steps.
> Repo home: `C:\Data\repo\claudetokenadvisor`. Last updated 2026-06-19.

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
    pricing.py + pricing.json   # notional cost computation, per-model rates (editable)
    limits.py        # Layer1 auto-detect tier from ~/.claude.json; shipped caps table; user overrides
    reviewer.py      # AI advisory: score 1-10 + suggestions; Sonnet default / Opus deep / Haiku auto / Batch
    db.py            # SQLite schema + upserts (idempotent re-ingest, keyed on uuid/requestId)
    export.py        # CSV export of session/prompt/score summaries
    api.py           # FastAPI routes
    config.py        # data path, plan tier, caps, pricing, API key (settings)
  frontend/          # React + Vite + Recharts (dashboard, sessions, window view, prompt detail, settings)
  PLAN.md            # this file — the orchestration source of truth
  pricing.json
  advisor.db         # generated, gitignored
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
