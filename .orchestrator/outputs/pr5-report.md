# PR5 Audit Report — repo_name + context_tokens_estimate

## Summary
PR5 adds two additive nullable columns to the `events` table and populates them during ingest.
Branch: `advisor-v2`. Commit SHA: `5c38212a8180362e687d2200bca2cea6116aed5d`.

---

## Files Changed

| File | Change |
|---|---|
| `backend/db.py` | DDL: added `repo_name TEXT` and `context_tokens_estimate INTEGER` to `events` CREATE TABLE; `_run_migrations()`: additive ALTER TABLE for both columns on existing DBs; `upsert_event()`: includes both columns in INSERT/UPDATE, supplies `None` defaults so legacy callers without these keys continue working |
| `backend/parser.py` | Added `_extract_repo_name(cwd)` helper (last PurePosixPath segment, normalises Windows backslashes); `_parse_line()` now computes `repo_name` and `context_tokens_estimate` (assistant turns only; NULL for user/system/summary) |
| `backend/tests/test_pr5.py` | 25 new tests (new file) |
| `backend/tests/fixtures/session_pr5.jsonl` | New fixture with Windows path cwd, Unix path cwd, and no-cwd events for round-trip verification |

---

## Commits

| SHA | Message |
|---|---|
| `5c38212` | feat(pr5): add repo_name + context_tokens_estimate to events (CTA-007/008) |

---

## Acceptance Criteria

### ✅ Columns populate on re-ingest; context estimate matches the locked formula

**Formula (plan §1):** `context_tokens_estimate = input_tokens + cache_read_input_tokens + cache_write_5m_tokens + cache_write_1h_tokens`

Hand-computed fixture verification (`session_pr5.jsonl`):
- `pr5-asst-001`: input=100, cache_read=200, cache_5m=300, cache_1h=400 → estimate=**1000** ✅
- `pr5-asst-002`: input=50, all cache=0 → estimate=**50** ✅
- User/system/summary turns → estimate=**NULL** ✅

All 25 PR5 tests pass.

### ✅ Migration is additive and idempotent

`_run_migrations()` uses `PRAGMA table_info` guard before each `ALTER TABLE`. Running it twice on the same DB does not raise — verified by `TestMigrationIdempotency::test_run_migrations_twice_is_safe`.

### ✅ Backup taken before touching the live DB

Live DB (233 MB) backed up to `advisor.db.pr5.bak` before migration was applied. Migration applied with `_run_migrations()` on the live `advisor.db`; both new columns confirmed present after migration.

---

## Test Results

- **PR5 tests:** 25/25 passed
- **Full suite:** 118/119 passed
- **Pre-existing failure:** `test_timestamp_append.py::TestPartialLineAppend::test_complete_then_partial_only_complete_captured` — confirmed pre-existing (fails on unmodified PR4 HEAD). Not caused by PR5.

---

## Deviations

None. Implementation follows the locked definitions in plan §1 exactly.

---

## Notes for PR6

- `repo_name` and `context_tokens_estimate` are now populated on every new ingest. Existing rows in the live DB have `NULL` in both columns — PR6 or a later backfill step can optionally UPDATE existing rows from the already-stored `cwd` and token columns.
- The `context_tokens_estimate` series (ordered by `timestamp` within a `session_id`) is the input for the Context Bloat Tracker (C3, Phase 2 / PR6+).
- No new API routes or frontend changes were made — those belong to Phase 2.
