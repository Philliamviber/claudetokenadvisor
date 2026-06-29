# PR9 Audit Report — FR-013 Model Recommendation per PR Task Type

## Commit

| SHA | Message |
|-----|---------|
| `5c00181` | feat(pr9): add FR-013 per-run model recommendations and savings (closes #14) |

## Files Changed

| File | Change |
|------|--------|
| `backend/model_rec.py` | Added `_savings_estimate()` helper, `get_run_model_recommendations()`, extended `get_model_recommendations_by_task()` with optional `run_id` |
| `backend/api.py` | Added `GET /runs/{run_id}/model-recommendations` route; extended `GET /model-recommendations/by-task` with optional `run_id` query param |
| `backend/tests/test_model_rec_run.py` | New test file — 27 tests (unit + TestClient integration) |
| `frontend/src/api.ts` | Added `PrModelRec`, `RunModelRecsResponse` types, `getRunModelRecs()` helper |
| `frontend/src/pages/Advisor.tsx` | Added `ModelRecsPanel` component, rendered inside `EfficiencyPanel` |

## Acceptance Satisfied

### 1. `python -m pytest backend/tests/test_model_rec_run.py -q` passes
All 27 tests pass. Key cases covered:
- Docs PR using Opus → `has_mismatch=True`, positive `potential_savings_usd`
- Savings math verified: 100K input + 20K output on Opus vs Haiku = $0.80
- Run-level savings sums across all mismatched PRs
- No-mismatch PR (Sonnet on implementation) → savings=0.0
- Mixed run (one mismatch, one not) correctly splits
- Empty run, null session_id edge cases

### 2. TestClient `GET /runs/{run_id}/model-recommendations` returns per-PR fields
- `task_type` — inferred from branch via `classify_task_type(branch=branch)`
- `recommended_model` — from `TASK_MODEL_RECOMMENDATIONS` table
- `actual_model` — most-used model in session events (by event count)
- `has_mismatch` — `True` when actual model tier > recommended model tier
- Run-level `potential_savings_usd` — sum across mismatched PRs

### 3. `gh issue close 14` → CLOSED
Issue #14 (FR-013) closed via `gh issue close 14`.

## Savings Calculation

Savings = actual_cost_at_actual_rates - actual_cost_at_recommended_rates

Uses the actual token breakdown from `prompts` table (input + output + cache_read + cache_write_5m + cache_write_1h) with rates from `pricing.json`. Returns 0.0 if no token data or either model is unknown to pricing.

Example: docs PR on Opus with 100K input + 20K output tokens:
- Opus: (100K×$5 + 20K×$25) / 1M = $1.00
- Haiku: (100K×$1 + 20K×$5) / 1M = $0.20
- Savings: $0.80

All values are notional estimates — advisory only.

## Deviations

None. All scope items implemented.

## What PR10 Must Know

- `get_run_model_recommendations(conn, run_id)` is available for import from `backend.model_rec`
- The `GET /runs/{run_id}/model-recommendations` route returns `advisory_note` with the standard advisory caveat
- `get_model_recommendations_by_task` now accepts `run_id=None` as optional parameter; existing behaviour unchanged when omitted
- Frontend `ModelRecsPanel` is rendered as a sub-section inside `EfficiencyPanel` sharing the run selector
- Full test suite: 932 passed, 0 failed after PR9
