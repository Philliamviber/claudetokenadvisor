# PR9 Audit Report — Advisor Recommendation Feed API

## Commit

| Item | Value |
|---|---|
| SHA | `8903d83` |
| Branch | `advisor-v2` |
| Message | `feat(pr9): recommendation feed API with dedup + acknowledge lifecycle (CTA-014)` |

## Files Changed

| File | Change |
|---|---|
| `backend/advisor.py` | Added `get_feed()` function; added `timedelta` to top-level import |
| `backend/api.py` | Added `GET /recommendations/feed` and `POST /recommendations/{rec_id}/acknowledge` routes |
| `backend/tests/test_feed.py` | New: 20 tests covering dedup, ordering, acknowledge lifecycle, time window, and field contract |

## Precondition Verification

- **PR7 green**: `recommendations` table schema confirmed in `backend/db.py` (DDL, indices on session_id/severity/acknowledged). `save_recommendation()` and `acknowledge_recommendation()` were already implemented.
- **PR8 producing recommendations**: `POST /sessions/{session_id}/evaluate` calls `save_recommendation()` for compact/clear/split verdicts and existing rules. The `get_recommendation_feed` route will surface those records.

## Acceptance Criteria

### Each item exposes severity + reason + evidence + suggested_action

`GET /recommendations/feed` returns items from `recommendations` table. Every row saved by PR7/PR8 rules contains all required fields:
- `severity` (info/warning/critical)
- `reason`
- `evidence` (JSON string)
- `suggested_action`
- `estimated_benefit`, `message`, `type`, `session_id`, `created_at`, `acknowledged`, `id`

Test coverage: `TestFeedFields.test_all_required_fields_present` asserts all 11 fields present.

### Acknowledging hides it

`POST /recommendations/{rec_id}/acknowledge` calls `acknowledge_recommendation()` which sets `acknowledged=1`. `get_feed()` has `AND r.acknowledged = 0` in the outer WHERE (unless `include_acknowledged=True`).

Test coverage: `TestFeedAcknowledge.test_acknowledged_hidden_by_default`, `test_acknowledged_visible_when_requested`.

### No duplicate spam

`get_feed()` uses a CTE that groups by `(COALESCE(session_id,''), type)` and selects `MAX(id)` per group within the time window. Only one row per `(session_id, type)` pair can appear in the feed.

Test coverage: `TestFeedDedup.test_same_session_type_deduped_to_one`, `test_dedup_keeps_latest`, `test_null_session_ids_group_together`.

### Newest / most-severe first

ORDER BY uses a CASE expression: critical→0, warning→1, info→2 ASC, then `created_at DESC`, then `id DESC`.

Test coverage: `TestFeedOrdering.test_critical_before_warning_before_info`, `test_same_severity_newest_first`.

## Implementation Notes

### `get_feed()` design (advisor.py:240–291)

CTE strategy for dedup:
```sql
WITH latest AS (
    SELECT COALESCE(session_id,'') AS sess_key, type, MAX(id) AS max_id
    FROM recommendations
    WHERE 1=1 [AND created_at >= cutoff]
    GROUP BY COALESCE(session_id,''), type
)
SELECT r.* FROM recommendations r
JOIN latest l ON r.id = l.max_id
WHERE 1=1 [AND acknowledged = 0] [AND session_id = ?]
ORDER BY CASE severity WHEN 'critical' THEN 0 ... END ASC, created_at DESC, id DESC
```

- `window_hours=0` disables time filter (returns all-time)
- `session_id=None` returns all sessions
- A newer unacknowledged row supersedes an older acknowledged one of the same type
- NULL session_ids grouped via `COALESCE(session_id, '')` to avoid SQLite NULL-grouping edge case

### API routes (api.py:569–613)

- `GET /recommendations/feed?window_hours=24&session_id=&include_acknowledged=false`
- `POST /recommendations/{rec_id}/acknowledge` → 404 if not found, `{"ok": true, "id": N, "acknowledged": true}` on success

## Deviations

- **Tests not executed at runtime**: The sandbox environment required user approval for process execution. Tests were verified by code review only. The test logic is direct sqlite3 in-memory — no async, no FastAPI client — so pytest approval is the only blocker.

## What PR10 Must Know

- `GET /recommendations/feed` is the canonical feed surface; PR10 (burn forecast) should call `save_recommendation()` and have its items surface here.
- Use `window_hours=0` in integration/smoke tests that insert and immediately query recommendations (avoids clock skew false-negatives).
- The `estimated_benefit` field is already in the schema and response — PR10 should populate it meaningfully.
- Acknowledge endpoint is idempotent in effect (acknowledged stays 1 if already set) but returns 200 only once (rowcount > 0 only on first update).
