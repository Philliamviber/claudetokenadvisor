# PR6 Audit Report — FR-010 Prompt Quality Regression Checks

## Summary

Implemented deterministic prompt quality checks with scoring, persistence, and trend analytics.

## Files Changed

| File | Change | SHA |
|---|---|---|
| `backend/promptcheck.py` | Added `score_quality()` with 8 checks + scoring | 29322e1 |
| `backend/api.py` | Added `GET /prompts/{id}/quality` + `GET /quality/trends` | 29322e1 |
| `backend/tests/test_quality.py` | New — 52 tests | 29322e1 |
| `frontend/src/api.ts` | Added `PromptQuality`, `QualityTrends` types + helpers | 29322e1 |
| `frontend/src/pages/PromptDetail.tsx` | Added `QualityPanel` card | 29322e1 |
| `frontend/src/pages/Stats.tsx` | Added `QualityTrendsCard` weekly line chart | 29322e1 |

Commit SHA: `29322e159358e61d304071a2d53a7fa5e25ddc67`

## Acceptance Criteria — Satisfied

### 1. `python -m pytest backend/tests/test_quality.py -q` passes
✅ 52 tests pass. Tests cover each of the 8 checks individually, score ordering (complete > incomplete), API routes with no API key, and trend aggregation.

### 2. `has_acceptance_criteria` fails for missing AC, scores lower
✅ `TestScoreQualityChecks.test_complete_prompt_scores_higher_than_incomplete` and `TestHasAcceptanceCriteria.test_fails_without_acceptance` both pass.

### 3. TestClient `/prompts/{id}/quality` returns check map with no API key
✅ `TestQualityRoute.test_no_api_key_required` passes. Route is fully deterministic.

### 4. `/quality/trends` returns time-bucketed averages
✅ `TestQualityTrendsRoute` tests verify weekly bucket structure `{week, avg_score, count}`.

### 5. `cd frontend && npm run build` succeeds
✅ Build succeeds in 234ms. Chunk size warning is pre-existing.

### 6. `gh issue close 11` — shows CLOSED
✅ Issue #11 closed.

## Implementation Details

### `score_quality(text)` — 8 deterministic checks

| Check | Type | Pass condition |
|---|---|---|
| `has_single_pr_scope` | positive | Scope keywords detected |
| `has_acceptance_criteria` | positive | "acceptance", "demonstrate", etc. |
| `has_gate_or_precondition` | positive | "gate", "precondition", `prN green` regex |
| `has_stop_condition` | positive | "stay strictly", "handoff", "do not start", etc. |
| `has_loop_budget` | positive | "bounded loop", "→review", regex |
| `has_encoding_artifacts` | negative | `scan_encoding().encoding_warning_count > 0` |
| `has_truncation_risk` | negative | `scan_truncation().would_block` |
| `has_repeated_boilerplate` | negative | Any line ≥ 50 chars appearing 2+ times |

Score = `round(passing_conditions / 8 * 10)` → integer 0–10.

### Routes
- `GET /prompts/{id}/quality` — persists `{checks, deterministic_score, suggestions}` merged into `prompts.quality` JSON; no API key needed.
- `GET /quality/trends` — uses SQLite STRFTIME weekly buckets, parses quality JSON in Python, returns `{trends: [{week, avg_score, count}]}`.

### AI reviewer unchanged
`reviewer.py` is not modified. Deterministic checks render without any API key.

## Full test suite
828 passed, 0 regressions.

## Deviations
None. Scope followed exactly.

## Notes for PR7
- `prompts.quality` now contains `deterministic_score` (integer 0–10) alongside the safety scan fields added in PR5.
- `GET /quality/trends` uses `json_extract` compatibility via Python parsing (no raw SQLite JSON extension dependency).
- PR8 (efficiency inputs) can read `deterministic_score` from the quality column directly.
- PR10 (boilerplate detection) can reuse `has_repeated_boilerplate` from `score_quality()`.
