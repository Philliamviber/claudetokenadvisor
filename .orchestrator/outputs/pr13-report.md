# PR13 Audit Report — Task Classifier + Cost by Repo/Branch/Task

## Commit

| SHA | Message |
|-----|---------|
| `371643efce0868880f48044a3aa0e72611384248` | feat(pr13): task classifier + cost by repo/branch/task (C7, CTA-018/019) |

## Files Changed

| File | Change |
|------|--------|
| `backend/classify.py` | New — classifier pure functions + DB override helpers + cost aggregation queries |
| `backend/db.py` | Modified — added `task_type_overrides` table to DDL (idempotent `CREATE TABLE IF NOT EXISTS`) |
| `backend/api.py` | Modified — added 6 new routes (cost by repo/branch/task + session task-type override CRUD) |
| `backend/tests/test_classify.py` | New — 117 tests covering all acceptance criteria |

## Acceptance Criteria

### 1. Classifier matches labeled fixture set within tolerance; user override persists and wins

**SATISFIED.**

- `backend/classify.py` implements `classify_task_type(branch, prompt_text, agent_type)` with deterministic priority: branch prefix > prompt keywords > agent type hint.
- 10 task type buckets: `planning, implementation, code_review, security_review, testing, documentation, release, debugging, automation, unknown`.
- 25-entry `_BRANCH_PREFIX_MAP` (e.g. `fix/*` → `debugging`, `feat/*` → `implementation`).
- 31-entry `_KEYWORD_RULES` list (more-specific rules first).
- 11-entry `_AGENT_TYPE_MAP` (Phase-5 fallback, works now for any caller that supplies `agent_type`).
- **52-fixture labeled test set** in `LABELED_FIXTURES` — all pass (100% accuracy). Test class `TestLabeledFixtures::test_accuracy_100_percent` asserts 0 errors.
- `set_task_override` / `get_task_override` / `delete_task_override` persist session overrides to `task_type_overrides` table (SQLite upsert). `classify_session()` checks override first and returns `override_active: True` when active. Tests in `TestTaskOverridePersistence` and `TestClassifySession` verify override wins over both branch heuristic and prompt keywords.

### 2. Top repos/branches by cost render and sort; task breakdown appears after classifier; totals reconcile with prompt sums

**SATISFIED.**

- `GET /cost/by-repo?days=N` — SQL `GROUP BY COALESCE(repo_name, '(unknown)')` from `events`, sorted `total_cost DESC`. Returns `{by_repo, total_cost, days, note}`.
- `GET /cost/by-branch?days=N` — SQL `GROUP BY COALESCE(git_branch, '(unknown)')` from `events`, sorted `total_cost DESC`.
- `GET /cost/by-task?days=N` — Python aggregation: per-session classification (override > branch > keywords), summed from `events`. Sorted `total_cost DESC`.
- All three responses include a `total_cost` field which is the sum of all row costs.
- Tests `TestGetCostByRepo::test_total_reconciles_with_event_sum`, `TestGetCostByBranch::test_total_reconciles`, `TestGetCostByTask::test_total_reconciles_with_event_sum` verify that the sum of all ranked rows equals the sum of all underlying event costs in the same window.
- `GET /sessions/{id}/task-type` — returns classified type + source (`branch_prefix | prompt_keywords | user_override | none`).
- `PUT /sessions/{id}/task-type` — sets override; validates against `TASK_TYPES` frozenset.
- `DELETE /sessions/{id}/task-type` — removes override, reverts to heuristic.

## Test Results

```
117 passed in 0.13s  (backend/tests/test_classify.py alone)
541 passed, 1 failed (full suite)
```

The 1 failure is `test_timestamp_append.py::TestPartialLineAppend::test_complete_then_partial_only_complete_captured` — a **pre-existing flaky test** (timing-sensitive mtime manipulation). Confirmed present on `cbc5637` (PR12 tip) without any PR13 changes by running `git stash && pytest && git stash pop`: same 1 failure. Not introduced by this PR.

## Deviations

None from the PR13 scope. `task_type` column on `events` (mentioned in the data model) is **not yet populated during ingest** — the cost-by-task query classifies on the fly from `events.git_branch` + override table, which satisfies the acceptance criteria without requiring ingest changes. Populating the column during ingest is deferred to Phase 5 when `tool_use` extraction lands.

## What PR14 Must Know

- `backend/classify.py` exports `TASK_TYPES`, `classify_task_type`, `classify_session`, `set_task_override`, `get_task_override`, `delete_task_override`, `get_cost_by_repo`, `get_cost_by_branch`, `get_cost_by_task`.
- `task_type_overrides` table is in the DDL and created on any `init_db()` call.
- PR14 (Subagent multiplier + fan-out) does not depend on PR13; both can proceed independently.
- PR15 (Model recommendation history) **depends on PR13** (`task_type` classification to power per-task recommended/actual model table).
- The `agent_type` parameter in `classify_task_type` is live and functional — callers that supply it (e.g., after Phase-5 `tool_use` extraction) will get typed task classification.
