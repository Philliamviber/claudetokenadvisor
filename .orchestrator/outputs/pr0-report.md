# PR0 Audit Report — Shared contracts and run-grouping data model

## Commit
- SHA: `b847d9f15886910c63dff2879996cba77420cc83`
- Branch: `advisor-v2`
- Files changed: `CLAUDE.md` (new), `backend/db.py` (modified)

## Files changed

### `CLAUDE.md` (created)
Repo-root contract document covering:
- Advisory-only / notional-cost principle (section 1)
- `runs` and `pr_runs` table schemas with column reference (section 2)
- `.orchestrator/flags` STATUS: GREEN / STATUS: RED convention (section 3)
- Build & test commands including idempotency checks (section 4)
- Issue-closing protocol (section 5)
- Additive-migration rule (section 6)

### `backend/db.py` (modified)
1. **DDL additions** appended to the `DDL` string:
   - `CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, repo TEXT, branch TEXT, start_time TEXT, end_time TEXT, pr_count INTEGER, total_notional_cost REAL, status TEXT, source TEXT)`
   - `CREATE TABLE IF NOT EXISTS pr_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, pr_number INTEGER, session_id TEXT, repo TEXT, branch TEXT, flag_status TEXT, status TEXT, review_score INTEGER, notional_cost REAL, total_tokens INTEGER, runtime_minutes REAL, loop_count INTEGER, efficiency_score REAL)`
   - `CREATE INDEX IF NOT EXISTS idx_pr_runs_run ON pr_runs(run_id)`
   - `CREATE INDEX IF NOT EXISTS idx_pr_runs_session ON pr_runs(session_id)`

2. **`_run_migrations` extension**: adds `idx_pr_runs_unique` unique index on `(run_id, pr_number)` if not present — enables `ON CONFLICT(run_id, pr_number)` in upsert.

3. **New helpers**:
   - `upsert_run(conn, run)` — keyed on `run_id`, updates end_time/pr_count/total_notional_cost/status on conflict
   - `upsert_pr_run(conn, pr_run)` — keyed on `(run_id, pr_number)` via unique index, updates all mutable fields on conflict

## Acceptance checklist

| Item | Result |
|---|---|
| `init_db()` twice is a no-op (idempotent ok) | ✅ PASS |
| `runs` and `pr_runs` tables present after init | ✅ PASS (`tables ok`) |
| `python -m pytest backend/tests -q` — no regressions | ✅ 673 passed, 0 failed |
| `CLAUDE.md` exists at repo root | ✅ created |
| CLAUDE.md mentions advisory-only | ✅ section 1 |
| CLAUDE.md mentions `pr_runs` model | ✅ section 2 |
| CLAUDE.md mentions `STATUS: GREEN` flag convention | ✅ section 3 |

## Precondition check
Tests were confirmed green (673 passed) before any edits.

## Deviations
None. All scope items implemented exactly as specified.

## Note for PR1
- `upsert_run` and `upsert_pr_run` are available in `backend/db.py`
- The unique constraint on `pr_runs(run_id, pr_number)` is created via migration (not DDL) to handle existing DBs — callers relying on `ON CONFLICT(run_id, pr_number)` must ensure `_run_migrations` has run (i.e. call `init_db()` first)
- No existing routes, tables, or columns were modified
