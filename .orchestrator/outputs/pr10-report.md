# PR10 Audit Report — Weekly + Session Burn Forecast (C1, CTA-015)

## Files Changed

| File | Change | Commit |
|------|--------|--------|
| `backend/forecast.py` | New — pure-function forecast module | 665450e |
| `backend/tests/test_forecast.py` | New — 26 unit tests | 665450e |
| `backend/api.py` | Added `GET /forecast/weekly` endpoint | 665450e |

## Commit

- `665450e feat(pr10): weekly burn forecast + time-to-threshold advisor (C1, CTA-015)`

## Acceptance Criteria Satisfied

### 1. Projected weekly % + four time-to-threshold values render

- `compute_weekly_forecast()` in `backend/forecast.py` returns `by_model` list where each entry includes:
  - `weekly_pct` — current week % of cap (null when caps unknown)
  - `projected_pct` — projected % by reset at current burn rate
  - `time_to_50pct`, `time_to_80pct`, `time_to_90pct`, `time_to_100pct` — ISO timestamps or `"exceeded"` or `null`
- `GET /forecast/weekly` endpoint in `api.py` exposes all fields.
- Tests: `TestComputeWeeklyForecast::test_four_threshold_keys_present`, `test_pct_computed_when_cap_known`, `TestHoursToThreshold::*`.

### 2. Plain-English recommendation emitted

- `_severity_and_advice()` in `forecast.py` returns `(severity, advice)`:
  - `projected_pct >= 95` → critical: "Stop non-essential automation until reset."
  - `projected_pct >= 80` → warning: "Reduce subagents, run /compact, avoid long-context automation."
  - else → ok: "On pace — projected weekly usage is X%."
- The endpoint also saves a `weekly_burn_forecast` recommendation to the advisor feed when `worst_projected_pct >= 80` (via `save_recommendation()`).
- Tests: `test_advice_rendered`, `test_severity_critical_above_95pct`, `test_severity_warning_at_high_projected`, `test_severity_ok_when_low_usage`.

### 3. With caps unknown: absolute totals + reset countdown, no fake %

- When `caps_known=False`, all `weekly_pct`, `projected_pct`, and `time_to_Xpct` fields are `null`.
- `aggregate.weekly_tokens` + `hours_to_reset` / `reset_at` always populated regardless of caps.
- Advice message mentions actual token count and reset countdown.
- Tests: `test_caps_known_false_no_fake_pct`, `test_caps_unknown_advice_mentions_absolute_tokens`, `test_no_pct_when_cap_unknown`.

## Test Results

```
26 passed in 0.05s  (backend/tests/test_forecast.py)
301 passed in 1.69s (full suite — 4 pre-existing failures unrelated to PR10)
```

Pre-existing failures (confirmed present before PR10 on git stash):
- `test_feed.py::TestFeedTimeWindow::test_old_items_excluded_by_window` — `r.created_at` SQL column alias bug in `get_feed()` CTE (PR9 issue)
- `test_feed.py::TestFeedTimeWindow::test_recent_items_included` — same
- `test_feed.py::TestFeedFields::test_empty_feed_when_no_recs` — same
- `test_timestamp_append.py::TestPartialLineAppend::test_complete_then_partial_only_complete_captured` — flaky mtime-based test, passes in isolation, fails only when full suite runs (timing-dependent)

## Implementation Notes

- **Weekly reset boundary**: `next_weekly_reset_utc()` uses calendar-week Monday 00:00 UTC. This is a reasonable approximation; Claude's actual reset schedule is not publicly documented.
- **Rate computation**: uses last 24h tokens from `prompts` table divided by 24. If no activity in last 24h, rate=0 for that model.
- **Feed emission**: `emit_recommendations=true` (default) → fires one `weekly_burn_forecast` recommendation to the advisor feed when projected usage crosses 80%. Uses `save_recommendation()` from PR7/PR9; dedup via the existing `(session_id=None, type='weekly_burn_forecast')` window in `get_feed()`.
- **No LLM calls**: verified by `TestNoNetworkCalls::test_forecast_imports_no_network_libraries`.

## What PR11 Must Know

- `GET /forecast/weekly` returns `worst_projected_pct` (float or null) — the worst per-model projected % across all models. PR11's weekly-usage factor (10 pts) can read this directly.
- `forecast["severity"]` is `"ok" | "info" | "warning" | "critical"` — maps naturally to the risk score escalation.
- The `weekly_burn_forecast` recommendation type is in the feed with `session_id=None` (global, not per-session).
- `caps_known=False` degrades to absolute counts; PR11's weekly factor should treat unknown caps as 0-weight or skip the factor gracefully.
