# PR3 Audit Report — Incremental Rebuild + Ingest Lock

## Summary

Implemented BUG-1 (O(history) full rebuild on every request) and BUG-6
(no ingest lock → concurrent ingests corrupt DB or raise "database is locked").

---

## Files Changed

| File | Change |
|---|---|
| `backend/sessions.py` | Added `incremental_rebuild(new_events)` (56 lines) |
| `backend/api.py` | Added `threading`, `_INGEST_LOCK`, import of `incremental_rebuild`; modified both ingest routes |
| `backend/tests/test_incremental.py` | New file — 10 tests (204 lines) |

**Commit SHA:** `a19e1c1`

---

## Acceptance Criteria

### 1. Full-vs-incremental reconciliation test passes

`backend/tests/test_incremental.py` — class `TestReconciliation`:

- `test_single_session_matches_full_rebuild` — inserts 4 events, runs `rebuild_all()`,
  clears derived tables, runs `incremental_rebuild(events)`, asserts session token totals,
  prompt token totals, window_id assignments, and window prompt_count all match.
- `test_two_sessions_match_full_rebuild` — same for 2 sessions.
- `test_incremental_only_updates_touched_session` — adds events only to sess-A; verifies
  sess-B's prompt and window_id are untouched; verifies new prompt u3 appears in sess-A.
- `test_empty_new_events_is_noop` — `incremental_rebuild([])` returns `{"sessions":0,...}`
  and leaves DB state unchanged.
- `test_window_assignment_consistent_after_incremental` — two prompts within a 30-min gap
  land in the same window under both full and incremental rebuild.

### 2. Concurrent ingest returns 409, not corruption or `database is locked`

`backend/tests/test_incremental.py` — class `TestIngestLock`:

- `test_lock_exists_on_api_module` — `api._INGEST_LOCK` is a `threading.Lock`.
- `test_second_acquire_fails_when_locked` — held lock cannot be re-acquired (non-reentrant).
- `test_trigger_ingest_returns_409_when_lock_held` — acquires lock in test, calls
  `trigger_ingest()` directly, asserts `HTTPException(409)` with "already in progress".
- `test_trigger_force_reparse_returns_409_when_lock_held` — same for force-reparse route.
- `test_lock_released_after_successful_ingest` — after a mocked successful ingest,
  `_INGEST_LOCK.locked()` is False.
- `test_lock_released_after_ingest_exception` — `parse_all` raises; lock still released;
  propagated as `HTTPException(500)`.
- `test_concurrent_threads_only_one_proceeds` — Thread t1 holds lock while inside slow
  `parse_all`; main thread calls `trigger_ingest` and gets 409; t1 subsequently gets 200.
  Exactly one 409 and one 200 in results.

---

## Design Decisions

**Incremental rebuild algorithm:**
- Identifies `touched_session_ids` from new_events.
- For each touched session: re-fetches ALL events for that session from DB (correct, since
  prior events may have been re-ordered by BUG-5 normalisation in PR2).
- Rebuilds session aggregate and prompts for those sessions only.
- Re-assigns windows globally from the `prompts` table (no `raw_json` blobs — lightweight).
  Window assignment must be global because windows are cross-session and time-ordered.
- Updates `window_id` on all prompts in-place (idempotent).

**Why global window re-assignment is safe:**
- `assign_windows` is deterministic and purely functional over prompt timestamps.
- New prompts are always at the tail (append-only ingest), so existing window IDs are
  stable; only the most recent window may grow or a new one may be created.
- Running it on all prompts is O(prompts) not O(events); prompts table has no `raw_json`.

**Lock design:**
- `threading.Lock()` at module level in `api.py` (`_INGEST_LOCK`).
- `acquire(blocking=False)` in both ingest routes; 409 is raised BEFORE the `try` block,
  so the `finally: release()` only runs when the lock was actually acquired.
- Startup lifespan (one-time, before requests) is not gated by the lock (safe: no
  concurrent requests can arrive before the ASGI server starts accepting them).
- Force-reparse keeps `rebuild_all()` (full rebuild) since it resets ingest state and
  re-reads every event; `incremental_rebuild` would work too (all events become "new")
  but the full rebuild path is explicit and reviewed.

---

## Deviations

None. Scope strictly limited to BUG-1 + BUG-6 / CTA-006.

---

## PR4 Must Know

- `incremental_rebuild` is the standard ingest path; `rebuild_all` is now admin-only
  (force-reparse route and first startup).
- The `sessions` count returned by `incremental_rebuild` is the number of **touched**
  session IDs, not the total session count.
- Window re-assignment reads from the `prompts` table; any field added to prompts in PR4
  (e.g. `has_subagents`, `subagent_fanout`) will be populated by `upsert_prompt` in the
  incremental path automatically.
- `_INGEST_LOCK` is importable from `backend.api` for test access.
