# aitokenadvisor10

A **dockerized web app to review your Claude token usage and cost.** It imports
your stats from up to three sources and shows cost, token volume, rate-limit/cap
proximity, and per-model / per-project breakdowns.

This is a clean restart of an earlier prototype. The key change: instead of
guessing your usage by parsing local logs and comparing to invented rate-limit
caps, aitokenadvisor10 leads with **Anthropic's official Usage & Cost Admin API**
for authoritative numbers, and treats local parsing and OpenTelemetry as
additional sources. See `PLAN.md` for the full post-mortem of what failed before.

## The three data sources

| Source | Gives you | Auth | Works for |
|---|---|---|---|
| **A. Usage & Cost Admin API** | Real tokens **and USD cost** by model / workspace / day | Admin API key `sk-ant-admin01-…` | Claude **Console / Platform** (pay-as-you-go) orgs |
| **B. Claude Code OpenTelemetry** | Live token / cost / session metrics | none (config) | Claude Code on **any** plan |
| **C. Local transcript parsing** | Per-prompt / per-session drill-down | none | Claude Code, this machine |

> Which one applies to you depends on your account. **A** is the only source of
> real dollar cost — use it if you have a paid API organization. **B/C** cover
> Claude Code usage (incl. Pro/Max), where Anthropic does **not** publish exact
> token caps, so the cap view is approximate and user-configured.

## Quick start

```bash
cd aitokenadvisor10
cp .env.example .env
#  Edit .env:
#   - set ANTHROPIC_ADMIN_KEY=sk-ant-admin01-...   (source A — the real numbers)
#   - everything else has a working default
docker compose up --build
```

Then open **http://localhost:8080**. Click **Import** on the dashboard to pull
data. (With no admin key set, source A is skipped and you'll still get local
transcript + OTEL data.)

## Wiring each source

### A — Usage & Cost Admin API
Create an **Admin** API key in Claude Console → Settings → Organization
(it starts `sk-ant-admin01-`, different from a normal `sk-ant-api…` key) and put
it in `.env` as `ANTHROPIC_ADMIN_KEY`. The importer pulls daily token usage
(`/v1/organizations/usage_report/messages`) and daily USD cost
(`/v1/organizations/cost_report`) for the last `ADMIN_IMPORT_DAYS` days.
*Not available for individual / subscription accounts — those have no Admin key.*

### B — Claude Code OpenTelemetry
The stack runs an OpenTelemetry Collector. Point Claude Code at it:

```bash
export CLAUDE_CODE_ENABLE_TELEMETRY=1
export OTEL_METRICS_EXPORTER=otlp
export OTEL_EXPORTER_OTLP_PROTOCOL=grpc
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317
claude   # use Claude Code normally; metrics flow to the collector
```

The backend scrapes the collector's Prometheus endpoint on import.

### C — Local transcripts
`~/.claude` is bind-mounted read-only into the backend. The parser walks
`projects/**/*.jsonl` for per-prompt token usage. Set `CLAUDE_DATA_DIR_HOST` in
your shell if your Claude data lives elsewhere.

## Dashboard

- **Dashboard** — total cost + tokens, daily cost line, daily token breakdown.
- **By model** — tokens and cost per model (real cost from A, notional estimate otherwise).
- **By project** — where your Claude Code tokens go, per repo (from C).
- **Sessions** — per-session token totals (from C).
- **Caps** — proximity to your 5-hour and weekly caps (approximate; set them in Settings).
- **Sources & Settings** — per-source status, import history, cap configuration.

## Development (without Docker)

```bash
# backend
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m pytest                 # run tests
uvicorn app.main:app --reload --port 8080

# frontend (separate terminal)
cd frontend
npm install
npm run dev                      # Vite dev server proxies /api -> :8080
```

## Layout

```
aitokenadvisor10/
  docker-compose.yml          backend + otel-collector
  otel/otel-collector-config.yaml
  backend/
    Dockerfile                multi-stage: build frontend, serve via FastAPI
    app/
      main.py                 app entry; serves API + SPA
      api.py                  /api routes (aggregates, import, settings)
      config.py db.py pricing.py caps.py
      sources/
        admin_usage.py        source A (Usage & Cost Admin API)  ← priority
        transcripts.py        source C (local JSONL)
        otel.py               source B (OTEL/Prometheus scrape)
    tests/                    pytest (parsers, pricing, prometheus)
  frontend/                   React + Vite dashboard
```

## Status

- Backend: all three sources, aggregates API, persisted settings, pytest suite — done.
- Dashboard: cost / tokens / caps / per-model / per-project — done.
- Docker: one-command `docker compose up --build`.

Roadmap to a public app (multi-tenant auth, Postgres, scheduled imports,
per-user Claude Code Analytics API) is in `PLAN.md`.
