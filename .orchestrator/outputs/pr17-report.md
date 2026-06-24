# PR17 Audit Report — Runaway Detection + Cost-per-Artifact + Risk/ROI Backfill

## Branch / SHA
- Branch: `advisor-v2`
- Commit: `fb27bf3c0b5c2e50c5fbf2ebf528179010557719`

---

## Files Changed

| File | Change |
|------|--------|
| `backend/runaway.py` | **New** — C8 runaway/wasted-loop detection module |
| `backend/tests/test_pr17.py` | **New** — 47 tests for all PR17 behaviour |
| `backend/risk.py` | Updated — activate repeated_errors + cost_since_last_change factors |
| `backend/agents.py` | Updated — agent ROI activated (files_changed / cost) |
| `backend/advisor.py` | Updated — rule_session_risk() accepts two new params |
| `backend/api.py` | Updated — new `/sessions/{id}/runaway` endpoint; risk endpoint updated |
| `backend/tests/test_pr15.py` | Updated — ROI assertions updated for PR17; artifacts table added to schema |

---

## Acceptance Criteria Verification

### ✅ error ≥ 3 AND no file change → critical stop
`detect_runaway()` in `backend/runaway.py:139-148`:
- Rule: `distinct_error_sigs >= ERROR_CRITICAL (3) AND distinct_files_changed == 0`
- Sets `severity="critical"`, `stop_recommended=True`
- Tests: `TestDetectRunaway::test_critical_on_errors_no_change` and `test_critical_requires_no_file_changes`

### ✅ cost-since-change ≥ $2 AND events ≥ 20 → warning
`detect_runaway()` in `backend/runaway.py:150-160`:
- Rule: `cost_since_last_change >= COST_WARN (2.0) AND events_since_last_change >= EVENTS_WARN (20)`
- Sets `severity="warning"`
- Tests: `TestDetectRunaway::test_warning_on_cost_and_events`, `test_warning_requires_both_cost_and_event_count`

### ✅ Evidence always returned
`get_runaway_evidence()` returns 8 keys: `error_count`, `distinct_error_sigs`,
`last_file_change_ts`, `cost_since_last_change`, `events_since_last_change`,
`total_session_cost`, `distinct_files_changed`, `cost_per_file_changed`.
Test: `TestDetectRunaway::test_evidence_always_returned`

### ✅ cost_per_file_changed computes
`backend/runaway.py:89-93`: `total_session_cost / distinct_files_changed` (None when 0 files).
Tests: `TestGetRunawayEvidence::test_cost_per_file_changed`, `test_cost_per_file_changed_none_when_no_files`

### ✅ Risk score gains all five factors (drop "partial_signals")
`backend/risk.py`: added `_errors_component()` (0–20) and `_cost_no_change_component()` (0–15).
`compute_session_risk()` accepts `repeated_errors` and `cost_since_last_change` kwargs.
`partial_signals = not (errors_available and cost_available)` — False when both supplied.
Full Critical (≥75) achievable: 30+25+10+20+15=100.
Tests: `TestComputeSessionRiskFiveFactors::test_partial_signals_false_when_both_new_factors_provided`,
`test_critical_reachable_with_all_five_factors`, `test_all_five_max_sums_to_100`
Backward compat: existing PR11 tests call without new params → `partial_signals=True` → all pass.

### ✅ Agent ROI column activated
`backend/agents.py`: correlated subquery `SELECT COUNT(DISTINCT a.file_path) FROM artifacts a WHERE a.session_id = events.session_id`.
ROI = `files_changed / total_cost` (float per dollar). `roi=0.0` when no files, `roi=None` when cost=0.
Tests: `TestAgentROI::test_roi_computed_when_files_changed`, `test_roi_zero_when_no_files`, `test_roi_none_when_zero_cost`

### ✅ API endpoint: GET /sessions/{session_id}/runaway
New endpoint in `backend/api.py:1152-1202`:
- Returns `is_runaway`, `severity`, `rule_triggered`, `evidence`, `recommendation`, `stop_recommended`
- Emits recommendation to feed when `is_runaway=True` and `emit_recommendation=True`

### ✅ Risk endpoint updated
`/sessions/{id}/risk` now imports `get_runaway_evidence` and passes `repeated_errors` + `cost_since_last_change` to `compute_session_risk()` — full five-factor score with `partial_signals=False`.

---

## Test Results

- **649 tests pass** (full suite minus 1 pre-existing failure in `test_timestamp_append.py`)
- **47 new PR17 tests** all pass
- **0 regressions** introduced
- Pre-existing failure: `TestPartialLineAppend::test_complete_then_partial_only_complete_captured` in `test_timestamp_append.py` — confirmed pre-dates PR17 (fails on PR16 HEAD too)

---

## Deviations
None. All acceptance criteria met exactly.

---

## Notes for PR18
- The advisor is now feature-complete for the deterministic core (all five risk factors active, runaway detection live, ROI computed).
- Remaining work per the plan is presentation/UI-layer work.
- `partial_signals` field is preserved in the API response for forward compatibility but will be `False` for all live API calls (all five factors are always passed from the database).
- The `distinct_error_sigs` deduplication uses normalized signatures from `command_events.error_sig` (populated by PR16 extraction). Sessions ingested before PR16 will have `error_count=0` until re-ingested.
