STATUS: GREEN
Branch: advisor-v2
SHA: fb27bf3c0b5c2e50c5fbf2ebf528179010557719
New files: backend/runaway.py, backend/tests/test_pr17.py
Modified: backend/risk.py, backend/agents.py, backend/advisor.py, backend/api.py, backend/tests/test_pr15.py
Tests: 649 pass, 0 regressions (1 pre-existing failure in test_timestamp_append.py unrelated to PR17)
PR18 handoff: Advisor deterministic core is feature-complete; all five risk factors active (partial_signals=False in live calls); runaway detection + ROI live; remaining work is presentation/UI layer.
