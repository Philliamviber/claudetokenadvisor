# PR7 Audit Report — Recommendations Table + Advisor Rules Engine Core

## Commit
- **SHA:** e61f7eaa164c5f952f3a4aa695644cebc286be7f
- **Branch:** advisor-v2
- **Message:** feat(pr7): recommendations table + advisor rules engine core (CTA-011)

## Files Changed
| File | Change |
|---|---|
| `backend/db.py` | Added `recommendations` table DDL + 3 indexes |
| `backend/advisor.py` | New — pure-function rules engine + persistence helpers |
| `backend/tests/test_advisor.py` | New — 50 unit tests |

## Acceptance Criteria Verification

### ✅ Rules are pure, unit-tested functions
- `rule_context_threshold(context_tokens, session_id=None)` — fires at 50k (info/context_growing), 100k (info/context_large), 150k (warning/context_approaching_limit), 180k (critical/context_too_large). Threshold ordering: largest first so only the highest-crossed threshold fires.
- `rule_high_cost_session(session_cost, session_id=None, threshold_dollars=2.0)` — fires warning at ≥$2.
- `rule_high_subagent_fanout(fanout, session_id=None, threshold=6)` — fires warning at ≥6 subagents.
- `evaluate_session(*, session_id, peak_context_tokens, session_cost, max_subagent_fanout)` — orchestrates all rules; all inputs keyword-only and optional.
- All functions take plain scalar data; no DB connections, no side effects.

### ✅ Recommendations persist to the table
- `save_recommendation(conn, rec)` → INSERT, returns row id.
- `get_recommendations(conn, session_id=None, include_acknowledged=False)` → newest-first (ORDER BY created_at DESC, id DESC).
- `acknowledge_recommendation(conn, rec_id)` → UPDATE acknowledged=1, returns bool.
- Schema test `test_init_db_creates_recommendations_table` verifies `init_db()` creates the table on a fresh DB.

### ✅ Zero network calls asserted
- `TestNoNetworkCalls::test_advisor_imports_no_network_libraries` reads `advisor.py`'s source and asserts none of `{anthropic, requests, httpx, urllib3, aiohttp, http.client}` appear in it.

## Test Results
```
50 passed in 0.10s  (backend/tests/test_advisor.py)
180 passed in 1.63s (full backend/tests/ suite)
```

## Deviations / Notes
- None. Scope stayed strictly within PR7 boundaries (no context-series analysis or compact/clear/split verdicts — those are PR8/C3/C4).
- The `recommendations` table uses `CREATE TABLE IF NOT EXISTS` in DDL so existing DBs get it on the next `init_db()` call without a separate migration step.
- Threshold thresholds match the plan exactly: 50k/100k/150k/180k for context; $2 for cost; 6 for fan-out.

## What PR8 Must Know
- Import from `backend.advisor`: `rule_context_threshold`, `save_recommendation`, `get_recommendations`, `Recommendation`.
- The `recommendations` table is already created; PR8 just calls `save_recommendation(conn, rec)` to emit into the feed.
- Context threshold rules are in PR7. PR8 should build on top: the context-series computation (per-turn series, cost-growth ratio) and the compact/clear/split verdict logic (C3/C4).
- `evaluate_session` is the extension point: add new rules by calling new rule functions and appending results to `results`.
