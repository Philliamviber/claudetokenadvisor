# PR11 Audit Report — Session Risk Score (C2, CTA-016)

## Summary
Implements the 0–100 session risk score with Low/Medium/High/Critical labels using
the three available factors (context 30, fan-out 25, weekly usage % 10). Deferred
factors (repeated errors 20, cost-since-change 15) contribute 0 and are marked
`partial_signals=True` until PR17.

---

## Files Changed

| File | Action | Purpose |
|---|---|---|
| `backend/risk.py` | Created | Pure score computation module (C2) |
| `backend/tests/test_risk.py` | Created | 73 unit tests pinning every threshold band and factor |
| `backend/advisor.py` | Modified | Added `rule_session_risk()` — wraps risk score, emits Recommendation to feed |
| `backend/api.py` | Modified | Added `GET /sessions/{session_id}/risk` endpoint + `_compute_worst_weekly_pct()` helper |

---

## Commit

`df02fd71965ea64bda63ceaff99da7ec1e7d21ad`
`feat(pr11): session risk score + Low/Med/High/Critical label (C2, CTA-016)`

---

## Acceptance Items

### 1. Each threshold band pinned by tests

`TestScoreLabel` in `test_risk.py` pins all four bands with hand-computed boundary values:
- **Low** (0–24): `score_label(0)=="low"`, `score_label(24)=="low"`
- **Medium** (25–49): `score_label(25)=="medium"`, `score_label(49)=="medium"`
- **High** (50–74): `score_label(50)=="high"`, `score_label(74)=="high"`
- **Critical** (75–100): `score_label(75)=="critical"`, `score_label(100)=="critical"`

`TestComputeSessionRisk` provides fixture-level band tests:
- Low: all-zero inputs → score 0
- Medium: `context=100k (15) + fanout=1 (8) + weekly=50% (4) = 27` → medium ✓
- High: `context=180k (30) + fanout=6 (25) = 55` → high ✓
- Critical-not-reachable: max inputs produce score 65 (high) — partial signals correctly cap at 65

### 2. label + top factors + recommendation render

`compute_session_risk()` returns:
- `score` (int), `level` (str), `partial_signals` (bool=True)
- `factors` list (5 entries, sorted by contribution desc): each has `name`, `weight`, `contribution`, `available`
- `recommendation` (plain-English text keyed to level)

`rule_session_risk()` in `advisor.py` wraps this and emits a `Recommendation` dict with:
- severity (`warning` or `critical`)
- type `"session_risk_score"` (distinct from AI `prompt_score`)
- evidence JSON containing `score`, `level`, `partial_signals`, `factors`
- reason citing top contributing factors + `[partial signals — error/cost factors active in PR17]`

API endpoint `GET /sessions/{session_id}/risk` returns the full `compute_session_risk` dict and optionally persists the recommendation to the feed.

### 3. Distinct from AI prompt_score

Verified: `risk.py` has no imports from `reviewer.py`; `rule_session_risk` uses type `"session_risk_score"` (not `"review"` or `"prompt_score"`). Test `TestNoNetworkCalls` asserts no network library in `risk.py`.

---

## Test Results

```
73 passed in 0.09s  (test_risk.py — PR11 tests)
374 passed, 4 failed total (full suite)
```

The 4 pre-existing failures (3 in `test_feed.py` due to missing `created_at` in test fixture schema, 1 in `test_timestamp_append.py`) were confirmed present before PR11 via `git stash` verification. PR11 introduced **zero new failures**.

---

## Factor Scoring Design (pinned by tests)

| Factor | Weight | Tiers |
|---|---|---|
| context_tokens | 30 | <50k→0, 50k→6, 100k→15, 150k→22, ≥180k→30 |
| subagent_fanout | 25 | 0→0, 1-2→8, 3-5→16, ≥6→25 |
| weekly_usage_pct | 10 | None/0-49%→0, 50-79%→4, 80-94%→7, ≥95%→10 |
| repeated_errors | 20 | **DEFERRED to PR17** → 0 |
| cost_since_last_change | 15 | **DEFERRED to PR17** → 0 |

Maximum score with partial signals = **65** (High band). Critical (≥75) requires PR17.

---

## Deviations

None. Implemented exactly as scoped in the orchestration plan.

---

## What PR12 Must Know

- `backend/risk.py` is a standalone pure-function module with no DB/network deps.
- `rule_session_risk()` is in `backend/advisor.py` and follows the same `Recommendation` TypedDict pattern as other rules — safe to call from any future rule orchestrator.
- The `GET /sessions/{session_id}/risk` endpoint returns `partial_signals=True`; this flag must remain True until PR17 backfills `repeated_errors` and `cost_since_last_change`.
- Pre-existing test failures (4) are unrelated to PR11 and should be tracked separately.
- PR12 (budget rules) has no dependency on this PR's code.
