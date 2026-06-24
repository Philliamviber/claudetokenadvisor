STATUS: GREEN
Branch: advisor-v2 @ e61f7eaa164c5f952f3a4aa695644cebc286be7f
Files: backend/advisor.py (new), backend/tests/test_advisor.py (new, 50 tests), backend/db.py (recommendations DDL)
Tests: 50/50 PR7 tests pass; 180/180 full suite passes.
Zero-network-call assertion: verified (static source scan in test suite).
PR8 handoff: import Recommendation + rule_context_threshold + save_recommendation from backend.advisor; table already exists; build context-series + compact/clear/split verdict (C3/C4) on top.
