# PR8 Audit Report — Context Bloat Tracker + Compact/Clear/Split Engine

## Commit
- **SHA:** 8ee8fb3
- **Branch:** advisor-v2
- **Message:** feat(pr8): context bloat tracker + compact/clear/split engine (C3/C4, CTA-012/013)

## Files Changed
| File | Change |
|---|---|
| `backend/advisor.py` | Added C3 series function, C4 verdict rules, `_infer_task_type`, `CONTEXT_BANDS` constant |
| `backend/api.py` | Added `GET /sessions/{id}/context-series` (C3) and `POST /sessions/{id}/evaluate` (C4) |
| `backend/tests/test_context_bloat.py` | New — 80 unit tests covering all new pure functions |

## Acceptance Criteria Verification

### ✅ Series renders per session; threshold notes at the right bands

**`compute_context_series(events)`** — accepts a list of event dicts with `timestamp`, `context_tokens_estimate`, `notional_cost` (any may be None). Returns:
- `series`: list of `{timestamp, context_tokens, notional_cost}` sorted by timestamp
- `band_crossings`: `{50000: ts|None, 100000: ts|None, 150000: ts|None, 180000: ts|None}` — first timestamp at or above each band
- `cost_growth_ratio`: float (last-half mean / first-half mean) or None if <2 data points or first-half mean = 0
- `peak_context_tokens`, `current_context_tokens`

**`GET /sessions/{session_id}/context-series`** — queries `events` table for the session's assistant turns, passes to `compute_context_series`, returns the result with `session_id` and an estimate disclaimer note.

Tests: `TestComputeContextSeriesStructure` (6 tests), `TestBandCrossings` (7 tests), `TestCostGrowthRatio` (6 tests). Band crossings pinned against exact fixture timestamps.

### ✅ compact ≥150k-active — rule fires and emits to feed

**`rule_compact(peak_context_tokens, session_id=None)`** — fires if `150_000 ≤ peak < 180_000`; returns `{type: "compact_recommended", severity: "warning", …}`. Suggests `/compact`.

Tests: `TestRuleCompact` (8 tests) — boundary conditions at 149_999, 150_000, 179_999, 180_000 and above all pinned.

### ✅ clear on repo/branch/topic change under high context

**`rule_clear_too_large(peak, session_id=None)`** — fires at `peak ≥ 180_000`; `{type: "clear_recommended", severity: "critical"}`.

**`rule_clear_on_context_change(peak, repo_names, branches, session_id=None)`** — fires if `peak ≥ 100_000` AND (>1 unique repo OR >1 unique branch). None/empty strings excluded from uniqueness count.

Tests: `TestRuleClearTooLarge` (5 tests), `TestRuleClearOnContextChange` (9 tests).

### ✅ split on ≥3 task types

**`_infer_task_type(branch)`** — maps branch prefix (`fix/`, `feat/`, `docs/`, `test/`, `chore/`, `ci/`, `release/`, `sec/`, etc.) to task type bucket; unknown prefixes → `"unknown"`.

**`rule_split_on_task_types(branches, session_id=None, min_task_types=3)`** — counts distinct non-`"unknown"` inferred task types across all branches in the session; fires if `count ≥ min_task_types`. Duplicate branches count once.

Tests: `TestInferTaskType` (21 parametrized cases), `TestRuleSplitOnTaskTypes` (10 tests) — including boundary: three `"unknown"` branches do NOT fire.

### ✅ verdict emitted to the feed

**`compute_compact_clear_split_verdict(peak, repo_names, branches, session_id=None)`** — priority chain:
1. `rule_clear_too_large` (≥180k)
2. `rule_compact` (150k–179k)
3. `rule_clear_on_context_change` (≥100k + context change)
4. `rule_split_on_task_types` (≥3 task types)

Returns `None` (= continue) when no rule fires.

**`POST /sessions/{session_id}/evaluate`** — queries DB for the session's events, runs `compute_compact_clear_split_verdict` + existing `evaluate_session` rules (PR7), calls `save_recommendation` for each triggered result, commits and returns `{verdict, recommendations_saved, recommendation_ids}`.

Tests: `TestComputeCompactClearSplitVerdict` (8 tests) — every priority ordering pinned by a test case.

## Test Results

```
80 passed in 0.09s   (backend/tests/test_context_bloat.py — PR8 tests only)
259 passed, 1 failed (full backend/tests/ suite)
```

The 1 failure (`test_timestamp_append.py::TestPartialLineAppend::test_complete_then_partial_only_complete_captured`) is a **pre-existing test-isolation bug** introduced before PR8:
- The test passes in isolation (`pytest backend/tests/test_timestamp_append.py::TestPartialLineAppend -v` → 5 passed).
- The test fails when `test_incremental.py` (a PR3-era file) runs first — that file leaves state that corrupts the partial-line offset check.
- Confirmed pre-PR8: running the old 180-test suite (without my new test file) also shows 1 failed.
- My PR8 changes (`advisor.py`, `api.py`, `test_context_bloat.py`) do not touch `parser.py`, `sessions.py`, or `db.py` — no path to this failure.

## Deviations / Notes

- **`rule_compact` range is 150k–179k** (not "≥150k"): context ≥180k is claimed by `rule_clear_too_large` first in the verdict chain, so the two rules are complementary without duplication.
- **"task still active" assumption**: C4 spec says "compact if context ≥150k AND task still active." Since there's no active-task signal yet, `rule_compact` treats any session with peak ≥150k as active. This is explicitly noted in the docstring.
- **"High context" for clear-on-change = 100k**: C4 spec says "under high context" without defining the threshold. 100k (the second band) is used as the defensible boundary.
- **Phase 5 rules** (`pause if error ≥3`): deferred per plan. The verdict returns `None` = continue when no current-PR rules fire; the pause rule wires in at PR17.

## What PR9 Must Know

- Import from `backend.advisor`: `compute_context_series`, `compute_compact_clear_split_verdict`, `rule_compact`, `rule_clear_too_large`, `rule_clear_on_context_change`, `rule_split_on_task_types`, `_infer_task_type`, `CONTEXT_BANDS`.
- `POST /sessions/{id}/evaluate` already saves verdicts to the `recommendations` table; PR9's feed API should dedupe by `(session_id, type)` to avoid spam.
- The pre-existing `test_incremental.py` test-pollution issue leaves `test_complete_then_partial_only_complete_captured` fragile in the full suite. PR9 may optionally isolate `test_incremental.py` (add `conn.close()` or reset ingest state after each test) — not a blocker, but it keeps the suite count honest.
