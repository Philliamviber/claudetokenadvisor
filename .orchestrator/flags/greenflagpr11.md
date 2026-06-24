STATUS: GREEN
Branch: advisor-v2
SHA: df02fd71965ea64bda63ceaff99da7ec1e7d21ad
Files: backend/risk.py (new), backend/tests/test_risk.py (new, 73 tests), backend/advisor.py (rule_session_risk added), backend/api.py (GET /sessions/{id}/risk added)
Tests: 73/73 PR11 tests pass; 4 pre-existing failures unchanged; 0 new failures.
Handoff for PR12: risk.py is a standalone pure module; rule_session_risk() emits type "session_risk_score" to the recommendations feed; partial_signals=True until PR17 adds error/cost factors.
