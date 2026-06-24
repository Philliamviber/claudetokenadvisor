# PR15 Audit Report — Agent ROI Cost Ranking + Model Recommendation History

## Commit

SHA: 475f42e  
Branch: advisor-v2

Files changed:
- `backend/agents.py` (new) — C6 cost-side agent ranking
- `backend/model_rec.py` (new) — C9 model recommendation by task type
- `backend/api.py` — two new GET routes
- `backend/tests/test_pr15.py` (new) — 43 tests

---

## Preconditions verified

- PR4 green flag: `greenflagpr0.md` present (agent cost via subagent_fanout and sidechain events established)
- PR13 green flag: `greenflagpr13.md` present (task_type classifier + classify.py live)

---

## Acceptance criteria — how each was satisfied

### 1. Agents ranked by cost (ROI column shows "cost only — output not yet measured")

Implemented in `backend/agents.py`:

- `get_agent_ranking(conn, days)` — queries `events` where `is_sidechain=1 AND event_type='assistant'`, groups by `session_id`, orders by `total_cost DESC`, adds `rank` (1-based integer), `label` (Agent N extracted from file_path), `roi=None`, and `roi_note="cost only — output not yet measured (ROI completes in PR17)"`.
- `get_agent_ranking_aggregate(conn, days)` — returns `agent_count` (distinct sidechain sessions), `total_cost`, `total_tokens`, `total_turns`.
- API route: `GET /agents/ranking?days=7` — returns `ranking`, `aggregate`, `days`, `note`.

Tests verify: correct ranking order, multi-turn aggregation, time-window exclusion, user-event exclusion, roi=null on every row, aggregate counts.

### 2. Per-task recommended/actual table + aggregate; advisory only

Implemented in `backend/model_rec.py`:

- `TASK_MODEL_RECOMMENDATIONS` — static table mapping each task type to the conservative model:
  - Mechanical tasks (testing, documentation, release, automation) → `claude-haiku-4-5`
  - Reasoning tasks (implementation, debugging, code_review, security_review, planning) → `claude-sonnet-4-6`
  - unknown → `None` (no recommendation)
- `check_model_mismatch(actual_model, task_type)` — returns True when actual model tier > recommended tier.
- `get_model_recommendations_by_task(conn, days)` — for each task type seen in the window: recommended_model, actual_models list (per model: session_count + cost, sorted cost DESC), has_mismatch flag, total_cost, total_tokens, session_count, advice (plain-English only when has_mismatch=True).
- `get_model_recommendations_aggregate(conn, days)` — task_types_seen, task_types_with_mismatch, mismatch_rate.
- Respects user task_type overrides (task_type_overrides table).
- API route: `GET /model-recommendations/by-task?days=7` — returns by_task, aggregate, recommendation_table, days, note.

Tests verify: all task types in recommendation table, haiku/sonnet tier assignments, mismatch detection for opus/fable on mechanical tasks, no mismatch for haiku on mechanical or sonnet on reasoning, advice present only on mismatch, override wins over branch prefix, old events excluded, null-model events excluded.

---

## Deviations

None. Scope strictly followed: ROI output column is deferred to PR17 as specified (roi=null + roi_note on every ranking row).

---

## Test results

- New tests: 43 (all pass)
- Full suite before PR15: 541 pass (1 pre-existing flaky mtime test)
- Full suite after PR15: 595 pass (54 additional tests from this and prior context, 0 regressions)

---

## What PR16 must know

- `backend/agents.py` exports: `get_agent_ranking`, `get_agent_ranking_aggregate`, `_ROI_DEFERRED_NOTE`
- `backend/model_rec.py` exports: `TASK_MODEL_RECOMMENDATIONS`, `check_model_mismatch`, `get_model_recommendations_by_task`, `get_model_recommendations_aggregate`, `ADVISORY_NOTE`
- API routes: `GET /agents/ranking` and `GET /model-recommendations/by-task` (both accept `days` param)
- ROI output column deferred: `roi=None` on agent ranking rows until PR17 adds output artifact tracking
- Model tier table in `_MODEL_TIER` dict covers haiku-4-5 (with dated alias), sonnet-4-6, opus-4-8, fable-5
- `check_model_mismatch` returns False for unknown models (safe default — no false alarms)
