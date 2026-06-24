STATUS: GREEN
Branch: advisor-v2 | SHA: 8903d83
Routes: GET /recommendations/feed (deduped, severity-ordered) + POST /recommendations/{id}/acknowledge (hides from feed).
Dedup: CTE groups by (session_id, type), keeps MAX(id) per pair within window_hours (default 24h).
Fields: severity, reason, evidence, suggested_action all present on every item.
Tests: 20 in backend/tests/test_feed.py (dedup, ordering, ack lifecycle, time window, fields).
PR10 note: call save_recommendation() from burn-forecast rules; items appear in feed immediately.
