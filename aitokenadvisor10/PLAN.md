# aitokenadvisor10 — Plan

A dockerized web app to review your Claude token usage and cost. This is a clean
restart of the earlier `claudetokenadvisor` prototype, designed around the
lesson learned from that attempt.

## What failed in the previous attempt (and why this is different)

`claudetokenadvisor` tried to reconstruct usage **entirely from local Claude Code
transcript files** (`~/.claude/projects/**/*.jsonl`) and then compare those
numbers against **hardcoded, guessed rate-limit caps** (its own `limits.py`
admits "Anthropic does not publish exact numeric limits"). The result:

- Headline numbers (window %, weekly cap %) were never trustworthy — they were
  inferred from logs and compared to invented limits.
- There was **no real API import**. The only outbound call was an optional
  AI prompt-review. Usage itself was never imported from any Anthropic API.
- It was never dockerized despite that being the stated goal; it was a
  Windows-local, two-terminal (`uvicorn` + `vite`) setup with hardcoded paths
  and ports.

So "gaining token statistics" was hard because the app picked the **hardest,
least reliable source** and guessed the rest.

## The three real sources of Claude token statistics

There is no single API that returns "your Claude stats." Which source you can
use depends on your account. aitokenadvisor10 supports all three:

| Source | Gives | Auth | Works for |
|---|---|---|---|
| **A. Usage & Cost Admin API** (`/v1/organizations/usage_report/messages`, `/v1/organizations/cost_report`) | Authoritative tokens + USD cost, grouped by model / workspace / API key / time | Admin API key `sk-ant-admin01-…` | Claude Console / Platform (pay-as-you-go) orgs |
| **B. Claude Code OpenTelemetry** (`CLAUDE_CODE_ENABLE_TELEMETRY=1` → OTLP) | Live token/cost/session metrics from Claude Code | none (config only); needs a collector — bundled here | Claude Code on any plan, incl. Pro/Max |
| **C. Local transcript parsing** (`~/.claude/projects/**/*.jsonl`) | Per-prompt / per-session token drill-down | none | Claude Code on any plan, this machine only |

**A is the authoritative source and the priority** — it returns the real
numbers the old app faked. **C** stays as a drill-down fallback. **B** is wired
via a bundled OpenTelemetry Collector so a dockerized deployment can capture
live Claude Code metrics without fragile log parsing.

## Architecture

```
                Anthropic Admin API  (source A — real cost + tokens)
                        │  (admin key)
   Claude Code ─OTLP→ otel-collector ─Prometheus scrape→  ┌──────────────┐
                        (source B)                        │   backend    │
   ~/.claude/*.jsonl ───────read────────(source C)──────▶ │  FastAPI +   │
                                                          │  SQLite      │
                                                          └──────┬───────┘
                                                                 │ /api + static
                                                          ┌──────▼───────┐
                                                          │  frontend    │
                                                          │ React/Vite   │
                                                          └──────────────┘
```

- **backend** — FastAPI, serves both the JSON API (`/api/...`) and the built
  React app. SQLite for storage (volume-mounted). One container.
- **otel-collector** — OpenTelemetry Collector; receives OTLP from Claude Code
  (4317/4318) and exposes a Prometheus endpoint the backend scrapes.
- **docker-compose** brings up backend + collector. `docker compose up` →
  open http://localhost:8080.

## Data model (SQLite)

- `usage_buckets` — Admin Usage API time buckets (tokens by model/workspace/key).
- `cost_buckets` — Admin Cost API daily cost (USD cents) by workspace/description.
- `transcript_events` — local JSONL per-prompt drill-down.
- `otel_metrics` — scraped Claude Code OTEL counter snapshots.
- `import_runs` — audit of each ingest (source, status, counts, errors).
- `settings` — persisted config + cap overrides.

## Dashboard (priorities from the user)

1. **Cost in $** — spend over time, by model and workspace (from Cost API).
2. **Token volume** — input / cache-read / cache-write / output trends (Usage API).
3. **Rate-limit / cap tracking** — proximity to 5h-window and weekly caps
   (clearly labeled approximate unless on an API org with real limits).
4. **Per-model & per-project breakdown** — where tokens/cost go.

## Roadmap to "public app"

- Multi-tenant auth (per-user admin keys stored encrypted, or OAuth).
- Postgres instead of SQLite.
- Background scheduler for periodic imports (currently on-demand + interval).
- The Claude Code Analytics API (per-user cost attribution) for orgs that have it.
