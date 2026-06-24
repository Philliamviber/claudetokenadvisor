STATUS: GREEN
Branch: advisor-v2
SHA: 665450e
New files: backend/forecast.py, backend/tests/test_forecast.py
Modified: backend/api.py (added GET /forecast/weekly)
Tests: 26 new passing; 301 total passing; 4 pre-existing failures unrelated to PR10
PR11 handoff: GET /forecast/weekly returns worst_projected_pct (float|null) and severity ("ok"|"warning"|"critical") — weekly-usage factor (10 pts) reads worst_projected_pct directly; caps_known=False means skip/zero-weight the weekly factor.
