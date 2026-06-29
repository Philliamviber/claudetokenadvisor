# Plan: Host ClaudeTokenAdvisor as a Server, Ingest Client `.claude` Data via Upload

## Context

ClaudeTokenAdvisor today is a **local-first, single-machine** tool: a FastAPI backend
(`backend/`) walks the local filesystem at `~/.claude/projects/**/*.jsonl`
(`backend/parser.py` → `_iter_jsonl_files`), parses transcripts into SQLite
(`advisor.db`), and a React/Vite SPA (`frontend/`) renders dashboards by calling
`http://localhost:8000`. Everything assumes the app runs **on the same machine** as
Claude Code.

You want to run it as a Docker image **on a server** and query a **client's** token
usage. Decisions you confirmed:
- **Central hosted SaaS** (you run one server).
- **Keep full prompt/response content** (needed for AI review + drill-down).
- **Single client for now**, but architected so it can become a public multi-tenant
  product later.

### The core correction (important)

There is **no "container escape" path** that lets a server-side container read a
remote client's local `~/.claude` folder. That's not a solvable bug — it's a hard
boundary (browser sandbox + network isolation). A server cannot reach into a remote
machine's disk. So the only workable hosted ingestion is **upload**:

- The **"browse" option is an upload**. Browsers can let a user pick their
  `~/.claude/projects` folder via `<input type="file" webkitdirectory>`, and the page
  POSTs the `.jsonl` files to the server.
- **Volume-mount ingestion** (`-v ~/.claude:/data:ro`, the current disk-scan path)
  only works when the container runs **on the same machine** as the `.claude` folder —
  i.e. self-hosted, not a central server querying remote clients.

This plan therefore builds the **upload-based hosted** model, while keeping the existing
local disk-scan path available behind a mode flag for self-hosted/dev use.

---

## Architecture Decision

Run **one container** that serves both the API and the built SPA from the same origin
(removes CORS complexity). Ingestion is via authenticated **file upload**. Data is
partitioned per client with a `client_id` baked into the schema from day one (retrofitting
tenancy later is a painful migration). A lightweight bearer-token auth layer is the seam
for real auth (OAuth/JWT) later.

```
Browser (client picks ~/.claude/projects folder)
   │  multipart upload of *.jsonl  (+ optional .claude.json)
   ▼
FastAPI container  ── /api/upload ──► parse lines ──► SQLite (client_id-scoped)
   │  serves built SPA at /                          (persisted on a volume)
   ▼
Dashboards query /api/* filtered by client_id
```

---

## Implementation Plan

### 1. Parser refactor — parse from uploaded content, not just disk
`backend/parser.py`
- `_parse_line()` is already pure and content-based — **reuse as-is** (add a `client_id`
  field to the returned dict).
- Add `parse_uploaded_jsonl(content: str, filename: str, client_id: str, conn)` that
  iterates lines, calls `_parse_line`, and upserts with `client_id`. It does **not** use
  the `ingest_state` offset/mtime logic (that exists only for local append-aware disk
  reads). Idempotency still holds via the `ON CONFLICT` upsert keyed on
  `(client_id, uuid)`.
- Keep `parse_all()`/`_iter_jsonl_files()` for `APP_MODE=local`; have them stamp the
  configured local `client_id`.

### 2. Multi-tenancy — add `client_id` everywhere (do this now)
`backend/db.py`, `backend/sessions.py`, `backend/api.py`
- Add `client_id TEXT NOT NULL` to `events`, `prompts`, `sessions`, `windows`,
  `reviews`, `ingest_state`.
- Change uniqueness/PKs to composite:
  - `events`: `UNIQUE(client_id, uuid)` (drop the global `uuid UNIQUE`)
  - `prompts`: `UNIQUE(client_id, prompt_uuid)`
  - `sessions`: PK `(client_id, session_id)`
  - `windows`: PK `(client_id, window_id)`
  - `reviews`: `UNIQUE(client_id, prompt_uuid)`
  - `ingest_state`: PK `(client_id, file_path)`
- Update every `ON CONFLICT(...)` target in `db.py` upserts to the composite key, and add
  `client_id` to each INSERT column list.
- Update **every read query** in `backend/api.py` (`/windows`, `/sessions`, `/prompts`,
  `/prompts/{id}`, `/stats`, `/usage/current`, export) to filter `WHERE client_id = ?`.
- Make `rebuild_all()` in `sessions.py` take a `client_id` and scope its
  `SELECT * FROM events` + all upserts to that client (rebuild one tenant at a time after
  their upload). The window/prompt grouping logic stays unchanged.

### 3. Lightweight auth + client identity (seam for future real auth)
New `backend/auth.py`; `backend/db.py` (new `clients` table)
- `clients(id TEXT PK, name TEXT, api_key_hash TEXT, plan_tier TEXT,
  cap_5h_tokens INT, cap_weekly_tokens INT, created_at TEXT)`.
- FastAPI dependency `get_current_client(authorization: Header)` resolving
  `Authorization: Bearer <key>` → `client_id`. Inject it into every route.
- For "single client now": seed one client + key at startup (env `BOOTSTRAP_CLIENT_KEY`),
  print it once. This is the exact place real auth (JWT/OAuth, signup, per-client API
  keys) slots in later — no route signatures change.
- **Per-client tier/caps move into the `clients` row** (today they live on the global
  `settings` singleton in `config.py`, which cannot be correct for multi-tenant).
  `limits.py:detect_tier()` (reads `~/.claude.json`) becomes: use the uploaded
  `.claude.json` tier if provided at upload, else the client's stored tier, else default.

### 4. Upload endpoint + frontend "Browse" flow
`backend/api.py` (new `POST /api/upload`); `frontend/src/pages/Upload.tsx`, `api.ts`, `Nav.tsx`
- Backend: `POST /api/upload` accepts `list[UploadFile]` (multipart). For each `.jsonl`,
  decode and call `parse_uploaded_jsonl(..., client_id)`. If a `.claude.json` is included,
  parse the tier and update the client row. After all files, call
  `rebuild_all(client_id)`. Enforce limits: max file count, max per-file size, max total
  upload (reject oversize; `log()` what was skipped). Return counts (files, events,
  sessions, prompts, windows).
- Frontend: new **Upload** page with `<input type="file" webkitdirectory multiple>`.
  Client-side, filter to `*.jsonl` (+ pick up `.claude.json`), then POST as
  `FormData`. Show progress and the returned summary. Add a route + Nav link.
  Note: `webkitdirectory` lets the user point at their whole `~/.claude/projects`
  folder in one click — this is the "browse" UX you described.

### 5. Single-origin serving + config for containers
`backend/api.py`, `backend/config.py`, `frontend/src/api.ts`, `frontend/vite.config.ts`
- Serve the built SPA from FastAPI: mount `frontend/dist` via `StaticFiles` with an
  SPA fallback to `index.html`; put all API routes under an `/api` prefix (via an
  `APIRouter`). Same-origin ⇒ the CORS middleware can be dropped for the container
  (keep permissive CORS only when `APP_MODE=local` dev with split ports).
- `config.py`: make `DB_PATH` env-overridable (default `REPO_ROOT/advisor.db`) so the
  DB can live on a mounted volume (e.g. `/data/advisor.db`). Add `APP_MODE`
  (`hosted` | `local`, default `hosted`). In `hosted` mode the `lifespan` startup must
  **not** call `parse_all()` (there is no `~/.claude` in the container) — only
  `init_db()` + client bootstrap; ingestion happens per upload.
- `frontend/src/api.ts`: `baseURL = import.meta.env.VITE_API_BASE ?? '/api'` and an
  axios interceptor that attaches the stored `Authorization` bearer key. Dev keeps
  `http://localhost:8000` via `VITE_API_BASE`.

### 6. Containerization
New `Dockerfile`, `docker-compose.yml`, `.dockerignore`
- Multi-stage `Dockerfile`: stage 1 (node) `npm ci && npm run build` → `frontend/dist`;
  stage 2 (python-slim) `pip install -r requirements.txt`, copy `backend/`,
  `pricing.json`, and built `dist`, run `uvicorn backend.api:app --host 0.0.0.0
  --port 8000`.
- `docker-compose.yml`: one `app` service, port mapping, a named volume mounted at
  `/data` for `advisor.db`, env (`ANTHROPIC_API_KEY`, `APP_MODE=hosted`,
  `DB_PATH=/data/advisor.db`, `BOOTSTRAP_CLIENT_KEY`).
- Put a TLS-terminating reverse proxy (Caddy/nginx/Traefik) in front in production —
  uploads carry sensitive content; HTTPS is mandatory. (Document, don't necessarily
  build, the proxy.)

---

## Files to Create / Modify

**Create:** `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `backend/auth.py`,
`frontend/src/pages/Upload.tsx`.

**Modify:** `backend/db.py` (schema + composite keys + `clients` table + `client_id` in
upserts), `backend/parser.py` (`parse_uploaded_jsonl`, `client_id`), `backend/sessions.py`
(`rebuild_all(client_id)`), `backend/api.py` (`/api` prefix, auth dependency on all
routes, `client_id` filters, `POST /api/upload`, hosted-mode lifespan, StaticFiles SPA),
`backend/config.py` (`DB_PATH`/`APP_MODE` env, per-client tier sourcing),
`backend/limits.py` (tier from client/upload, not `~/.claude.json`),
`frontend/src/api.ts` (baseURL + auth header + upload helper),
`frontend/src/components/Nav.tsx` (+ Upload link), `frontend/vite.config.ts` (env base),
`README.md`/`.env.example` (hosted setup, upload flow, the container-escape clarification).

---

## Security & Privacy Considerations (call out explicitly)

This is a real posture shift from "everything stays on your machine":
- The server now **stores clients' full prompt/response text**. Mandatory: HTTPS,
  authn on every route, **airtight `client_id` filtering on every query** (a missed
  filter = cross-tenant data leak), and a stated data-retention/deletion policy.
- Upload hardening: size/count caps, content-type/extension validation, graceful skip of
  malformed lines (parser already does this), and guard against zip-bomb-style huge files.
- Consider encryption at rest for the DB volume and a per-client "delete my data" endpoint
  before any public launch.
- SQLite is fine for single-tenant now; for public multi-tenant, plan a migration to
  Postgres (connection-per-request is already the pattern, easing this).

---

## Suggested Phasing

- **Phase 1 (server runs + browse-upload works, single client):** items 1, 4, 5, 6 with a
  bootstrap client + bearer key. Gets you a deployable container where you upload a
  client's `~/.claude/projects` and see their dashboards.
- **Phase 2 (true multi-client):** item 2 (composite keys) + item 3 (clients table, auth),
  which should be **baked into the same schema work in Phase 1** to avoid a migration —
  i.e. include `client_id` from the first DDL even while only one client exists.

---

## Verification

1. `docker compose build && docker compose up` — container starts, `GET /api/health`
   returns ok, SPA loads at `/`.
2. From the SPA Upload page, select a real `~/.claude/projects` folder (or a sample set of
   `.jsonl` files). Confirm the upload summary reports non-zero events/prompts/windows.
3. Dashboard / Sessions / Prompts / Stats render the uploaded client's data; AI review
   still works for a prompt (server `ANTHROPIC_API_KEY`).
4. Restart the container — data persists (volume-backed `advisor.db`).
5. Tenancy check: seed a second client key, upload different data under it, confirm each
   client's API responses return **only** their own rows (no cross-tenant bleed).
6. `APP_MODE=local` regression: with `~/.claude` mounted, startup disk-scan still ingests
   and the dashboards work (self-hosted path intact).