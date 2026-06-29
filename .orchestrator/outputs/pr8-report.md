# PR8 Audit Report — FR-008: Per-PR Efficiency Scoring

## Summary

Implemented FR-008 end-to-end: efficiency scoring engine, API endpoint, advisor
rule, and UI surface.  All acceptance criteria satisfied.

---

## Commits

| SHA | Message |
|-----|---------|
| f268c3cc61abf91dca861c3f49b55f1fa3e3eb0f | feat(pr8): add FR-008 per-PR efficiency scoring (closes #9) |

Branch: `advisor-v2`

---

## Files Changed

| File | Change |
|------|--------|
| `backend/efficiency.py` | NEW — scoring engine with 7-factor weighted formula |
| `backend/advisor.py` | MODIFIED — added `rule_pr_efficiency` |
| `backend/api.py` | MODIFIED — extended `GET /runs/{run_id}`; new `GET /runs/{run_id}/efficiency` |
| `backend/tests/test_efficiency.py` | NEW — 24 tests |
| `frontend/src/api.ts` | MODIFIED — `EfficiencyRankedPr`, `RunEfficiency` types + `getRunEfficiency` |
| `frontend/src/pages/Advisor.tsx` | MODIFIED — `EfficiencyPanel` with run selector and ranked table |

---

## Acceptance Criteria Verification

### 1. `python -m pytest backend/tests/test_efficiency.py -q` passes

```
24 passed, 1 warning in 1.40s
```

Tests assert:
- Cheap/GREEN/0-loop PR outscores expensive/RED/high-loop PR
- Scores bounded to [1, 10]
- Monotonic ordering on 5-PR gradient (PR0 best → PR4 worst)
- Single-PR run defaults to 5.0

### 2. Full test suite — no regressions

```
905 passed, 1 warning in 12.88s
```

### 3. TestClient `GET /runs/{run_id}/efficiency` contract

- Returns `ranked` list of PRs each with numeric `efficiency_score` and `rationale` string
- `outliers.top_expensive` and `outliers.least_efficient` lists present
- Top-3 expensive: PR4 ($0.50), PR3 ($0.20), PR2 ($0.10) correctly flagged
- Bottom-3 inefficient flags set for runs with >3 PRs

### 4. `gh issue close 9`

```
✓ Closed issue Philliamviber/claudetokenadvisor#9 (FR-008: Add per-PR efficiency scoring)
```

---

## Formula Documentation

Seven factors (weights sum to 1.0):

| Factor | Weight | Direction |
|--------|--------|-----------|
| notional_cost | 0.25 | lower=better |
| total_tokens | 0.20 | lower=better |
| runtime_minutes | 0.15 | lower=better |
| loop_count | 0.15 | lower=better |
| cache_hit_ratio | 0.10 | higher=better |
| review_score | 0.10 | higher=better |
| outcome (flag_status/status) | 0.05 | GREEN=1.0, RED=0.0 |

Min-max normalization across peers in the same run.
Missing factors omitted with proportional weight redistribution.
Final: `1 + weighted_mean * 9`, clamped to [1, 10].

---

## Deviations

None. Implementation is strictly within PR8 scope.

---

## Handoff Notes for PR9

- `pr_runs.efficiency_score` column already exists in schema (DDL + upsert).
- `GET /runs/{run_id}/efficiency?persist=true` will write scores to DB.
- `EfficiencyPanel` in `Advisor.tsx` is self-contained; PR11 (Run Timeline) can
  import `getRunEfficiency` and color PRs by `efficiency_score` directly.
- `advisor.rule_pr_efficiency` is available for any PR that scores < 4.0.
