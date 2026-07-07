# ClaudeTokenAdvisor — v3.0 "Portable & Insightful" Orchestration Run-Sequence

> Machine-readable run sequence for **AutomationOrchestrator** (`Build-AutomationRepo`). This file is a
> NON-default plan path — the default `docs/plan.md` holds the completed v2 (advisor-v2) run and must not
> be overwritten. Each `## PR<N>` below becomes one fresh, isolated `claude -p` session with the repo as
> CWD, gated on a GREEN flag (the prior PR's acceptance being met).
>
> ```powershell
> # validate first (expect 14 PRs, zero warnings):
> Get-AutomationPlan  -Repo C:\Data\repo\claudetokenadvisor -PlanPath docs/plan30.md
> # then run:
> Build-AutomationRepo -Repo C:\Data\repo\claudetokenadvisor -PlanPath docs/plan30.md
> ```
>
> **Theme.** v2 made the advisor deep; v3.0 makes it (a) portable — history is importable/exportable so
> the app can run anywhere (container, cloud) without access to the local `~/.claude` directory or local
> env vars, (b) API-first — structured outputs, Batch API, Models API, and an optional Anthropic Admin
> Usage/Cost connector replace fragile local-only assumptions, and (c) far more explorable — global
> slicers, six new chart types, and full-text prompt search.
>
> **Stack (already built, v2):** Python + FastAPI + SQLite backend (51 routes, 1,002 green tests);
> React + Vite + Recharts frontend (8 pages). All advisor scoring deterministic; AI review on-demand only.
>
> **Standing rules (apply to every PR):**
> - `python -m pytest backend/tests -q` must be green before AND after the PR (no regressions).
> - Additive migrations only (see CLAUDE.md §6): `CREATE TABLE IF NOT EXISTS` / `ADD COLUMN`; `init_db()`
>   twice must be a no-op.
> - All cost figures stay **notional** (`notional_cost` naming; advisory-only language) per CLAUDE.md §1.
> - Never store raw secrets: continue routing all stored text through `backend/redact.py`.
> - Flag protocol per CLAUDE.md §3/§5: exactly one `greenflagprN.md`/`redflagprN.md` with first line
>   `STATUS: GREEN` / `STATUS: RED`, plus `.orchestrator/outputs/prN-report.md`.
> - GitHub issue mapping: each PR closes its `v3.0 PR<N>` issue — PR0→#19, PR1→#20, PR2→#21, PR3→#22,
>   PR4→#23, PR5→#24, PR6→#25, PR7→#26, PR8→#27, PR9→#28, PR10→#29, PR11→#30, PR12→#31, PR13→#32.
>   Ops issue #18 (merge advisor-v2 → master) is operator-handled, outside this run.
>
> **Verified API facts baked into this plan (do not re-derive from memory):**
> - Current model IDs: `claude-fable-5` ($10/$50 per MTok), `claude-opus-4-8` ($5/$25),
>   `claude-opus-4-7` ($5/$25), `claude-opus-4-6` ($5/$25), `claude-sonnet-5` ($3/$15 sticker;
>   $2/$10 intro through 2026-08-31), `claude-sonnet-4-6` ($3/$15), `claude-haiku-4-5` ($1/$5).
>   Cache read ≈ 0.1× input rate; cache write 1.25× (5m TTL) / 2× (1h TTL).
> - Structured outputs: `client.messages.parse(..., output_format=PydanticModel)` or
>   `output_config={"format": {"type": "json_schema", "schema": ...}}` — the old top-level
>   `output_format` param on `messages.create()` is deprecated.
> - Batch API: `client.messages.batches.create(requests=[Request(custom_id=..., params=...)])`,
>   poll `retrieve(id).processing_status == "ended"`, stream `.results(id)`; results are UNORDERED —
>   key by `custom_id`. 50% price discount on all token usage.
> - Models API: `client.models.list()` / `client.models.retrieve(id)` — live model IDs + capabilities
>   (no prices; prices stay in `pricing.json`).
> - Admin Usage/Cost API: `GET /v1/organizations/usage_report/messages` and
>   `GET /v1/organizations/cost_report`; requires an **Admin API key** (`sk-ant-admin01-...`);
>   **unavailable for individual (Pro/Max personal) accounts** — must degrade gracefully.

## PR0 — Foundation: CI triggers, LICENSE, env-configurable DB path

### Scope
- Fix `.github/workflows/ci.yml` triggers: currently `push`/`pull_request` are restricted to
  `[master, main]`, so the active `advisor-v2` branch gets **zero CI runs**. Change `push.branches` to
  `["**"]` (keep the PR trigger as-is).
- Add an MIT `LICENSE` file at repo root (repo owner, current year); mention it in README.
- Make the SQLite path env-configurable: `backend/config.py` currently hardcodes
  `DB_PATH = REPO_ROOT / "advisor.db"` while `.env.example` documents `DATABASE_PATH` as "not currently
  read". Honor `DATABASE_PATH` (default unchanged) so a container can mount a volume at e.g.
  `/data/advisor.db`. Update `.env.example` + README table.
- Untrack any committed `frontend/dist/*` artifacts (`git rm --cached`), ensure `frontend/dist/` is
  gitignored (build output should never be committed).

### Gate
Clean working tree on a feature branch off `advisor-v2`; `python -m pytest backend/tests -q` green
(1,002 tests at time of writing).

### Acceptance
- Full pytest suite green.
- `DATABASE_PATH=<tmp>/test.db uvicorn backend.api:app` creates/uses the DB at that path (add a unit
  test that sets the env var and asserts `config` resolves it).
- `LICENSE` exists with MIT text; `ci.yml` push trigger covers all branches; no `frontend/dist` files
  tracked by git.

### Handoff
Every later PR gets CI on its branch; the DB path knob is the seam PR3/PR4 (import/export) and any
future container build rely on.

## PR1 — API portability: `/api` prefix, Vite proxy, relative URLs, env-driven CORS

### Scope
- Restructure `backend/api.py` route registration onto a FastAPI `APIRouter` and include it twice: at
  `""` (legacy paths keep working) and at `"/api"` (canonical prefix for any deployed origin). `/health`
  must respond at both.
- Frontend: change `frontend/src/api.ts` `baseURL` from hardcoded `http://localhost:8000` to
  `import.meta.env.VITE_API_BASE ?? '/api'`; fix `getExportUrl()` (currently builds an absolute
  `http://localhost:8000/...` string) to use the same base.
- Add a Vite dev-server proxy in `frontend/vite.config.ts`: `/api` → `http://localhost:8000`.
- CORS origins from env: `CORS_ORIGINS` (comma-separated), defaulting to the current localhost list.
  Document in `.env.example` + README.

### Gate
PR0 green.

### Acceptance
- Full pytest suite green; add tests asserting a representative route (e.g. `/health`, `/prompts`)
  answers identically at `/health` and `/api/health`.
- `npm run build` + `tsc -b` pass; grep of `frontend/src` shows no remaining hardcoded
  `http://localhost:8000` literal.
- With backend on a non-default port and `VITE_API_BASE` set, the frontend still reaches it (documented
  smoke check in the PR report).

### Handoff
The app no longer assumes same-machine, fixed-port topology — precondition for hosted/serving PRs
(PR3, PR12).

## PR2 — Persistent settings

### Scope
- Add a `settings` table (`key TEXT PRIMARY KEY, value TEXT`) via the additive-migration path in
  `backend/db.py`, with `save_setting`/`load_settings` helpers.
- `Settings.__init__` load order: env vars first, then DB overrides (UI wins across restarts).
  `Settings.update()` (PUT /settings) writes changed values through to the DB. Never persist
  `anthropic_api_key` in plaintext to the DB — keep the key env/in-memory only and document why.
- Update the Settings page copy (remove "in-memory; restart server to reload from env") and README.

### Gate
PR1 green.

### Acceptance
- Full pytest suite green; new tests: PUT /settings → new `Settings()` instance (fresh process
  simulation) reflects the change; API key is absent from the DB file bytes.
- `init_db()` twice remains a no-op.

### Handoff
Runtime configuration survives restarts — required for any deployment where editing `.env` isn't
practical (containers, the hosted path).

## PR3 — Importable history: upload-based ingest (the cloud-critical seam)

### Scope
- Backend: `POST /api/import` accepting multipart `list[UploadFile]` of `.jsonl` transcripts (plus an
  optional `.claude.json` whose tier, if present, is applied via the PR2 settings store). Implement
  `parse_uploaded_jsonl(content, filename, conn)` in `backend/parser.py` reusing `_parse_line()` (already
  pure/content-based) and the existing redaction + `uuid`-keyed upserts, so re-importing the same files
  is idempotent and never double-counts. Skip the `ingest_state` offset logic (it exists only for local
  append-aware disk reads). After all files: `rebuild_all()`. Enforce caps (max file count, max per-file
  and total bytes; reject non-`.jsonl`); return a summary `{files, events, prompts, sessions, windows}`.
- Add `APP_MODE` env (`local` default | `hosted`): in `hosted` mode the startup lifespan runs
  `init_db()` only — no local `~/.claude` scan (the directory won't exist in a container/cloud host).
- Frontend: new **Import** page (`/import`, Nav link) with `<input type="file" webkitdirectory multiple>`
  so a user can point at their whole `~/.claude/projects` folder, client-side filter to `*.jsonl` +
  `.claude.json`, POST as `FormData`, show progress and the returned summary.
- Rationale (from `docs/plans/containerize/prompt.md`): a server can never reach a remote client's
  local disk — upload is the only workable hosted ingestion. This PR builds that seam now, single-user,
  without the multi-tenant schema work (that stays in the separate claudecontaineradvisor effort).

### Gate
PR2 green.

### Acceptance
- Full pytest suite green; new tests using existing fixtures: import `session_simple.jsonl` via
  TestClient multipart → events/prompts/windows counts match the disk-scan path for the same file;
  importing twice → identical counts (idempotent); oversize/too-many-files caps and wrong-extension
  rejections return 4xx with a clear message.
- With `APP_MODE=hosted`, startup does not touch `CLAUDE_DATA_DIR` (assert no scan log / no error when
  the dir is absent).
- Import page renders, filters to `.jsonl`, and shows the summary (typecheck + lint pass).

### Handoff
History is now portable INTO any instance. PR4 makes it portable OUT; together they are the migration
path to a future cloud deployment.

## PR4 — History export/backup bundle

### Scope
- `GET /api/export/bundle` → streamed ZIP containing (a) a consistent snapshot of `advisor.db` (use the
  SQLite backup API — never copy a live DB file mid-write) and (b) a `manifest.json` (schema version,
  export timestamp, row counts, app version).
- `POST /api/import/bundle` → accept that ZIP and restore into a fresh DB path (refuse if the target DB
  already has events unless `?replace=true`; take a `.bak` of the old file first).
- Frontend: Export/Restore card on the Settings page with explicit warning copy for replace mode.
- Purpose: (1) local backup, (2) the second half of the migration path — a user moving to a hosted
  instance uploads either raw `.jsonl` (PR3) or this bundle.

### Gate
PR3 green.

### Acceptance
- Full pytest suite green; round-trip test: ingest fixtures → export bundle → restore into a temp
  `DATABASE_PATH` → row counts and a spot-checked prompt match exactly.
- Restore onto a non-empty DB without `replace=true` → 409; with it → old file backed up.

### Handoff
Backup/restore + migration story complete; ops docs updated in PR12.

## PR5 — Pricing refresh + Models API validation

### Scope
- Update `pricing.json` (rates per 1M tokens, USD, notional): add `claude-sonnet-5`
  (input 3.00 / output 15.00 / cache_write_5m 3.75 / cache_write_1h 6.00 / cache_read 0.30 — sticker
  rates; note the temporary $2/$10 intro pricing in `_comment` only, do not encode it),
  `claude-opus-4-7` and `claude-opus-4-6` (same rates as `claude-opus-4-8`: 5.00 / 25.00 / 6.25 /
  10.00 / 0.50), `claude-opus-4-5` (same Opus rates), `claude-sonnet-4-5` (same rates as
  `claude-sonnet-4-6`). Bump `_updated`.
- New route `GET /api/models/validate`: (a) list distinct model IDs seen in `events` with turn counts,
  flag those missing from `pricing.json`; (b) if an API key is configured, also call
  `client.models.list()` and annotate which pricing.json entries are live/retired/unknown. Cache the
  Models API result in-process (≥1h); degrade gracefully with no key (local-only report).
- Settings page: "Model coverage" panel rendering that report, with an amber banner when transcript
  models lack pricing (today those rows silently show `—` cost).

### Gate
PR4 green.

### Acceptance
- Full pytest suite green; `test_pricing`-style assertions for each newly added model ID
  (hand-computed per-turn cost).
- `/api/models/validate` works with no API key (returns the local coverage report) and its response
  shape is pinned by a test with a mocked Models API client.
- No route makes a network call at import time or during startup ingest.

### Handoff
Cost coverage is current and self-auditing; PR6/PR7 review features can safely offer Sonnet 5.

## PR6 — Reviewer upgrade: structured outputs + Sonnet 5

### Scope
- Replace the "Respond with JSON only" prompt-parse in `backend/reviewer.py` with SDK structured
  outputs: define a Pydantic `ReviewResult` (score 1–10, verdict, cost_efficiency, issues[],
  rewrite_suggestions[], claude_code_tips[], syntax_hints[]) and call
  `client.messages.parse(..., output_format=ReviewResult)`. Keep `_parse_json_response` as a fallback
  path if `parsed_output` is unavailable (e.g. refusal or SDK error) and log which path ran.
- Keep the rubric system prompt cached (`cache_control: ephemeral`) — do not let the schema change
  invalidate the stable prefix ordering (schema/format params are not part of the cached text prefix,
  but keep the rubric text byte-stable).
- Add `claude-sonnet-5` to `VALID_MODELS` and as a UI review option (label it as the newer Sonnet;
  keep `claude-sonnet-4-6` as the default for continuity this release).
- Store `schema_version` alongside cached reviews so future rubric/schema changes can invalidate
  selectively.

### Gate
PR5 green.

### Acceptance
- Full pytest suite green; reviewer tests mock the Anthropic client: parse-path success, fallback path
  on malformed/absent parsed output, 422 on empty prompt unchanged.
- No live API call in tests; `schema_version` present on new review rows; existing cached reviews still
  render.

### Handoff
Review results are schema-guaranteed — precondition for PR7's unattended batch ingestion.

## PR7 — Batch review of prompt history (50% cheaper back-scoring)

### Scope
- `backend/reviewer.py`: `create_batch_review(model, limit)` — select up to `limit` (default 100,
  max 500) unreviewed, non-empty prompts; submit ONE `client.messages.batches.create()` call with
  `custom_id = prompt_uuid` per request (same rubric + per-prompt user message as single review;
  8,000-char truncation applies). Record the batch in a new additive `review_batches` table
  (batch_id, model, requested, submitted_at, status, completed, errored).
- Routes: `POST /prompts/batch-review` (params `model`, `limit`) → `{batch_id, count}`;
  `GET /batch-review/{batch_id}` → poll `client.messages.batches.retrieve`, and when
  `processing_status == "ended"` stream `.results(batch_id)`, upserting each succeeded result into
  `reviews` keyed by `custom_id` (results are unordered — never rely on position) and marking the
  batch row complete. Idempotent: re-polling an ingested batch is a no-op.
- Frontend: "Batch review" button + status chip on the Prompts page (shows pending count, refresh
  poll button; note the 50% Batch API discount in the tooltip).

### Gate
PR6 green.

### Acceptance
- Full pytest suite green; tests mock the batches client end-to-end: create → poll (in_progress →
  ended) → results ingested into `reviews`, errored/expired results recorded but not stored as
  reviews; unordered results handled (fixture deliberately shuffled).
- No automatic submission — batch review is user-triggered only (advisory-only principle).

### Handoff
Whole-history scoring becomes affordable; quality-trend charts (PR9/PR10) get much denser data.

## PR8 — Global slicer bar (date / repo / branch / model / task type)

### Scope
- Backend: uniform optional filter params `since`, `until` (ISO dates), `repo`, `branch`, `model`,
  `task_type` on `/stats`, `/prompts`, `/sessions`, and the `/cost/by-*` trio. Push filtering into SQL
  (events/prompts/sessions already carry `repo_name`, `git_branch`, `model`, timestamps; task type via
  the PR-existing classifier tables). Keep default behavior identical when params absent.
- Frontend: a `FilterBar` component (date-range presets 7d/30d/90d/custom + repo/branch/model/task-type
  dropdowns populated from the data) rendered on Stats, Prompts, Sessions, and Advisor pages. Selected
  filters persist in URL search params (shareable/bookmarkable) and a small React context so navigation
  keeps the slice.
- This is the "slicers of data, prompts, and history" backbone — every chart added in PR9/PR10 must
  respect the active slice.

### Gate
PR7 green.

### Acceptance
- Full pytest suite green; per-route tests: each filter narrows results correctly and combinations
  compose (fixtures span ≥2 repos/branches/models/days).
- Typecheck/lint pass; filters round-trip through the URL (deep-link with `?repo=X&since=...` restores
  state).

### Handoff
PR9/PR10 charts consume the same query params; no chart ships that ignores the slice.

## PR9 — Analytics pack 1: trends over time

### Scope
- Backend: `GET /stats/daily` — per-day buckets (respecting PR8 filters) of tokens by class
  (input/output/cache_read/cache_write) and notional cost **stacked by model**; and
  `GET /stats/heatmap` — hour-of-day × weekday token totals plus per-calendar-day totals.
- Frontend (Stats page, honoring the slicer): (1) stacked area chart — daily notional cost by model;
  (2) calendar heatmap — GitHub-contribution-style daily token intensity for the selected range;
  (3) hour × weekday heatmap — when usage happens. Recharts where possible; the calendar/heatmap cells
  may be plain CSS-grid divs (no new heavy chart dependency without need).
- Follow an accessible sequential palette for heat intensity and consistent per-model series colors
  shared across all charts (define once, reuse).

### Gate
PR8 green.

### Acceptance
- Full pytest suite green; bucket math pinned by tests (fixture events across ≥3 days, 2 models —
  hand-computed daily totals, empty buckets zero-filled).
- Charts render with fixture-shaped data; typecheck/lint pass; all three visuals change when the
  slicer changes (verified in the PR report with screenshots or DOM assertions).

### Handoff
Time-dimension analytics done; PR10 adds the efficiency dimension.

## PR10 — Analytics pack 2: efficiency & cost structure

### Scope
- Backend endpoints (respecting PR8 filters): `GET /stats/cache-trend` — daily cache-hit-ratio
  (cache_read / (cache_read + input + cache_write)); `GET /stats/cost-by-repo-series` — top-N repos'
  daily cost for a stacked bar; `GET /stats/score-vs-cost` — per-prompt (notional_cost, review_score or
  deterministic quality score, model, tokens) scatter points; `GET /usage/window-history` — per-5h-window
  utilization vs the tier cap.
- Frontend (Stats + Dashboard): (1) cache-hit-ratio trend line with a target band (≥50% green zone —
  matches existing CacheEconomics thresholds); (2) cost-by-repo stacked bars; (3) scatter — cost vs
  score, point color = model (are expensive prompts actually better-scored?); (4) window-utilization
  history bars vs cap on the Dashboard.

### Gate
PR9 green.

### Acceptance
- Full pytest suite green; ratio/series math pinned by tests; scatter omits prompts with NULL cost
  rather than plotting 0.
- Typecheck/lint pass; all four visuals respect the global slicer.

### Handoff
The Stats surface now answers "where does it go, when, and was it worth it" — the core value-add ask.

## PR11 — Prompt Explorer: full-text search over history

### Scope
- Backend: SQLite FTS5 virtual table `prompts_fts(user_text)` kept in sync from prompt upserts
  (contentless or external-content FTS over `prompts`; rebuild hook inside `rebuild_all()`), additive
  and guarded so environments whose SQLite lacks FTS5 degrade to `LIKE` search with a logged warning.
  `GET /api/search?q=...` → ranked matches (prompt_uuid, snippet with highlight offsets, timestamp,
  model, cost, score), honoring PR8 filters.
- Frontend: search box on the Prompts page (debounced) rendering highlighted snippets; clicking a
  result deep-links to PromptDetail. Redacted text stays redacted (search runs over the stored,
  already-redacted `user_text`).

### Gate
PR10 green.

### Acceptance
- Full pytest suite green; search tests: multi-term query ranks the denser match first; snippets
  highlight; filter composition works; the `LIKE` fallback path is unit-tested.
- Typecheck/lint pass.

### Handoff
History is now explorable, not just chartable — completes the data/prompts/history slicing story.

## PR12 — Ops polish: ingest progress, production serving, privacy toggle, docs

### Scope
- `GET /ingest/status` → `{state: idle|running|done, files_done, files_total, events_indexed}` tracked
  in a module-level dict; startup lifespan and `POST /ingest` update it. Dashboard polls every 1s while
  running and shows a progress line (fixes the blank "Loading usage data..." on large libraries).
- Production mode: mount `frontend/dist` via `StaticFiles` with an `index.html` SPA fallback, guarded by
  `if dist.exists()` (backend still starts cleanly without a build). `make prod` target = build frontend
  then serve single-process. README "Production mode" section.
- "Hide prompt text" toggle on PromptDetail (session-persisted), default shown.
- Docs: README refresh — new pages (Import, Explorer), new charts, settings persistence, bundle
  backup/restore, `APP_MODE`, updated route table; capture 2 screenshots (Dashboard, Stats) into
  `docs/` and embed them; update `docs/features.md`.

### Gate
PR11 green.

### Acceptance
- Full pytest suite green; `/ingest/status` transitions covered by a test; with `frontend/dist` built,
  `GET /` serves the SPA and deep routes (e.g. `/stats`) return `index.html`; without dist, backend
  boots with no error.
- README route/page tables match the actual app (spot-check in report).

### Handoff
Single-process deployable app with visible ingest state — everything a Dockerfile needs later.

## PR13 — Optional Anthropic org connector + v3.0 release

### Scope
- Optional Admin Usage/Cost connector for org accounts: settings field `anthropic_admin_key`
  (env `ANTHROPIC_ADMIN_KEY`; in-memory/env only — never persisted to the DB, same rule as PR2).
  Routes `GET /api/org/usage` and `GET /api/org/cost` proxying
  `GET https://api.anthropic.com/v1/organizations/usage_report/messages` (bucket `1d`, group by model)
  and `GET /v1/organizations/cost_report`, with pagination (`has_more`/`next_page`) folded server-side
  and a ≥5-minute in-process cache (docs: data freshness ~5 min; poll ≤1/min).
- Stats page "Organization (Admin API)" panel: actual org tokens/cost by model vs the app's notional
  estimate for the same range, with explicit copy that this needs an **Admin API key from a Console
  organization** and is **unavailable for individual Pro/Max accounts** — panel hides cleanly when no
  admin key is set (the app remains fully functional without it; uploaded transcripts stay the primary
  data source).
- Release: bump app version to 3.0.0 (FastAPI `version=`, README badge/heading), changelog section
  summarizing PR0–PR13, tag `v3.0.0` on the release commit.

### Gate
PR12 green.

### Acceptance
- Full pytest suite green; connector tests mock HTTP: pagination folding, cache behavior, 401→ friendly
  "admin key invalid/insufficient" error, absent-key → 404/hidden feature (never a crash).
- Frontend panel renders only when the backend reports the connector configured; typecheck/lint pass.
- Version strings updated; `git tag v3.0.0` created locally (push is the operator's call per repo
  safe-push discipline).

### Handoff
v3.0 complete: portable history, API-first review pipeline, sliceable analytics, searchable prompts,
deployable single process, optional real-spend reconciliation.
