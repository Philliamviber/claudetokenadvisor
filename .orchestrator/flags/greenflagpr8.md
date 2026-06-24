STATUS: GREEN
Branch: advisor-v2
SHA: 8ee8fb3
PR8 delivered C3 (compute_context_series + /sessions/{id}/context-series) and C4 (compact/clear/split verdict rules + /sessions/{id}/evaluate) — 80 new unit tests all green.
Pre-existing test-isolation failure (test_incremental.py pollutes test_complete_then_partial_only_complete_captured) is out of PR8 scope; PR9 may fix it optionally.
PR9 scope: recommendation feed API — dedupe by (session_id, type), acknowledge/expire lifecycle (C12, CTA-014); import save_recommendation/get_recommendations from backend.advisor (PR7) and consume verdict types from PR8.
