# PR1 Audit Report — FR-001: Filter zero-token lifecycle sessions

## Summary

Implemented lifecycle session filtering across the full stack (backend schema,
session rollup logic, API routes, frontend). All 10 new tests pass; full suite
of 683 tests passes with zero regressions. Frontend build succeeds. GitHub
issue #2 closed.

---

## Files changed (commit 287b9c13f9b6dfec002e7a638f78e58bfb7a4f0e)

| File | Change |
|---|---|
| `backend/db.py` | `_run_migrations`: ADD COLUMN `is_lifecycle INTEGER DEFAULT 0` to `sessions`; `upsert_session`: INSERT/UPDATE `is_lifecycle` |
| `backend/sessions.py` | `build_cc_sessions`: sets `is_lifecycle=1` when `total_output_tokens==0` and `notional_cost` is null/0 |
| `backend/api.py` | `/sessions`: `include_lifecycle` query param, filters `WHERE is_lifecycle=0` by default; `/stats`: `include_lifecycle` param, `lifecycle_count` integer always returned; `/windows`: `include_lifecycle` param, filters windows with no non-lifecycle prompts |
| `frontend/src/api.ts` | `CCSession.is_lifecycle?: number`; `StatsData.lifecycle_count: number`; `getSessions(params?)` accepts `include_lifecycle`; `getStats(params?)` updated signature |
| `frontend/src/pages/Sessions.tsx` | Shows "Lifecycle/empty sessions: N (show)" toggle; toggle defaults to hidden |
| `frontend/src/pages/Stats.tsx` | Updated `getStats(...)` call for new signature |
| `backend/tests/test_lifecycle.py` | 10 tests: unit flag logic, API exclude/include, `lifecycle_count`, idempotent migration |

---

## Acceptance items

| Item | Status |
|---|---|
| `python -m pytest backend/tests/test_lifecycle.py -q` passes | ✅ 10/10 pass |
| `/stats` returns integer `lifecycle_count` | ✅ verified in `test_stats_returns_lifecycle_count` |
| `/sessions` returns fewer rows by default than with `?include_lifecycle=true` | ✅ verified in `test_sessions_default_fewer_than_include` |
| `cd frontend && npm run build` succeeds | ✅ built in 277ms, no type errors |
| `gh issue close 2` + `gh issue view 2 --json state` → `CLOSED` | ✅ issue #2 state=CLOSED |
| Full suite `python -m pytest backend/tests -q` green | ✅ 683 passed, 0 failed |

---

## Migration safety

- `_run_migrations` uses `PRAGMA table_info(sessions)` to existence-check before `ALTER TABLE`
- Running `init_db()` twice is a no-op (verified by `test_db_migration_idempotent`)
- No columns dropped or renamed — strictly additive

## Deviations

None. Scope implemented exactly as specified.

---

## Notes for PR2

- `is_lifecycle=1` sessions are in the DB; PR2 correlation queries should add
  `WHERE is_lifecycle = 0` (or join on sessions) to exclude them from any
  analytics that should reflect real usage.
- `lifecycle_count` in `/stats` gives PR2 a ready signal for how many sessions
  were filtered.
- The `include_lifecycle` param is consistent across all three endpoints
  (`/sessions`, `/stats`, `/windows`) — PR2 can rely on this convention.
