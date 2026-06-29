# PR4 Audit Report — FR-003 + FR-007 cost split and cache economics

**Branch:** advisor-v2  
**Commit:** 47ada5c  
**Date:** 2026-06-28  
**Issues closed:** #4 (FR-003), #8 (FR-007)

---

## Files Changed

| File | Change |
|------|--------|
| `backend/api.py` | Added `initial_prompt_share` to `get_prompt`; added `_compute_cache_economics` helper; added `GET /cache-economics` route; added `cache_economics` to `GET /runs/{run_id}` response |
| `backend/advisor.py` | Added `rule_cache_economics` pure function following `Recommendation` shape |
| `backend/tests/test_cost_split.py` | 7 tests for `initial_prompt_share` with hand-computed expectations (NEW) |
| `backend/tests/test_cache_econ.py` | 18 tests for `/cache-economics`, run cache economics, and `rule_cache_economics` (NEW) |
| `frontend/src/api.ts` | Added `InitialPromptShare`, `CacheEconomics` types; updated `PromptDetail` and `RunDetail`; added `getCacheEconomics()` |
| `frontend/src/pages/PromptDetail.tsx` | Added `InitialPromptSharePanel` component |
| `frontend/src/pages/Stats.tsx` | Added `CacheEconomicsCard` component with Recharts BarChart + summary metrics |

---

## Acceptance Verification

### ✅ `python -m pytest backend/tests/test_cost_split.py backend/tests/test_cache_econ.py -q`
25 tests pass. Includes:
- `test_pct_hand_computed`: pct = 0.05/1.0 * 100 = 5.0%
- `test_flag_optimize_loop_true_under_10pct`: 5% < 10% → True
- `test_flag_optimize_loop_false_at_or_above_10pct`: 50% ≥ 10% → False
- `test_cache_hit_ratio_hand_computed`: 1000/(6000+1000) = 0.1429
- `test_run_cache_hit_ratio_hand_computed`: 500/(3000+500) = 0.1429

### ✅ TestClient `/prompts/{id}` includes `initial_prompt_share`
Fields: `prompt_notional_cost`, `session_notional_cost`, `pct_of_session`, `flag_optimize_loop`.

### ✅ `/cache-economics` returns numeric `cache_hit_ratio`
Route: `GET /cache-economics` → `{ cache_hit_ratio: 0.1429, ... }`.  
Route excludes lifecycle sessions (is_lifecycle = 1).

### ✅ `cd frontend && npm run build` succeeds
TypeScript + Vite build completes without errors.

### ✅ `gh issue close 4 && gh issue close 8`
Both issues confirmed CLOSED.

---

## Implementation Notes

### `initial_prompt_share` logic
- Queries `sessions.notional_cost` for the prompt's parent session.
- `pct_of_session = prompt_cost / session_cost * 100` (None when session cost is 0).
- `flag_optimize_loop = pct_of_session < 10.0` — true when this prompt's cost is under 10% of session total, indicating the loop/subsequent turns dominate.

### `_compute_cache_economics` helper
- Shared between `GET /cache-economics` (global, non-lifecycle) and `GET /runs/{run_id}` (run-scoped by session_ids from pr_runs).
- `cache_hit_ratio = cache_read / (input + cache_read)` — fraction of read tokens served from cache.
- "Fresh sessions" = sessions with zero cache reads. Their cache-write costs represent repeated overhead.
- Uses `pricing._rates()` per model for estimated cache-write cost computation.

### `rule_cache_economics` advisor rule
- Returns `None` when ratio ≥ 0.3 (adequate).
- Returns `info` severity when ratio < 0.3 but overhead cost < $0.005.
- Returns `warning` severity when ratio < 0.3 and overhead cost ≥ $0.005.

---

## Full Test Suite
`python -m pytest backend/tests -q` → **746 passed, 1 warning** (no regressions).

---

## Handoff for PR5

- `initial_prompt_share.pct_of_session` and `cache_hit_ratio` are now available as efficiency signal inputs (noted in PR4 handoff: "Cache + cost-split metrics available as efficiency-score inputs for PR8").
- `GET /cache-economics` and the `cache_economics` block on `GET /runs/{run_id}` are stable and ready for consumption.
- No schema changes — all new data is computed at query time from existing `prompts`/`sessions` columns.
