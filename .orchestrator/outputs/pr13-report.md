# PR13 Audit Report — API Estimate Reconciliation (closes #1)

## Commit
SHA: 91bd6f3  
Branch: advisor-v2

## Files Changed
- `backend/db.py` — added `api_usage` table DDL + `CREATE INDEX idx_api_usage_ts` in both DDL string and `_run_migrations` guard; added `insert_api_usage()` helper
- `backend/reviewer.py` — after `client.messages.create()`, captures `response.usage`, costs it via `pricing.compute_turn_cost`, inserts into `api_usage` wrapped in `try/except` (never breaks review)
- `backend/api.py` — added `GET /api/usage` (over_time/by_model/totals) and `GET /api/cost-estimate` (basis/projection/by_model/by_workspace + `?review=true` AI narrative gated on key)
- `frontend/src/api.ts` — added `ApiUsageResponse`, `CostEstimateResponse` and related types; `getApiUsage()`, `getCostEstimate()` helpers
- `frontend/src/pages/Stats.tsx` — added `ApiUsageCostSection` component (real spend chart + estimate card with empty states); existing charts unchanged
- `backend/tests/test_api_usage.py` — 8 tests covering insert, reviewer logging, `/api/usage` empty + with data, `/api/cost-estimate` no-data + numeric projection + ai_narrative null path

## Acceptance Checklist

| Item | Status |
|---|---|
| `python -m pytest backend/tests/test_api_usage.py -q` — 8 tests pass | ✅ PASS |
| `/api/usage` returns `over_time`/`by_model`/`totals` | ✅ Verified via TestClient |
| `/api/cost-estimate?window_days=30` returns daily/weekly/monthly USD | ✅ Verified via TestClient |
| No API key → `ai_narrative` is null, numbers still present | ✅ Covered by `test_cost_estimate_numeric_projection` |
| `cd frontend && npm run build` succeeds, no new deps | ✅ Built in 228ms |
| `gh issue close 1` → CLOSED | ✅ Closed |
| Full suite (983 tests) passes with no regressions | ✅ 983 passed |
| DB init idempotent (init_db twice = no-op) | ✅ Confirmed |
| `api_usage` table exists after init | ✅ Confirmed |

## Schema
```sql
CREATE TABLE IF NOT EXISTS api_usage (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp             TEXT NOT NULL,
    model                 TEXT NOT NULL,
    input_tokens          INTEGER NOT NULL DEFAULT 0,
    output_tokens         INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens     INTEGER NOT NULL DEFAULT 0,
    cache_creation_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd              REAL,
    source                TEXT NOT NULL DEFAULT 'review'
);
CREATE INDEX IF NOT EXISTS idx_api_usage_ts ON api_usage(timestamp);
```

## Deviations / Notes for PR14
- `?review=true` AI narrative uses `claude-haiku-4-5` (cheapest model) with max_tokens=256 to keep cost low; degraded to null on any failure (key missing, network error, etc.)
- `by_workspace` in `/api/cost-estimate` uses `events.repo_name` (derives from cwd, set in PR5); will be empty for sessions where repo_name is NULL
- The migration in `_run_migrations` uses a table-existence check (`sqlite_master`) rather than `ALTER TABLE`, since we're creating a new table (not adding a column to an existing one)
