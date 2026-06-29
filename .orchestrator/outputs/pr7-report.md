# PR7 Audit Report — FR-006 + FR-011: Loop Budget and Run-Level Guardrails

## Branch / SHA
- Branch: `advisor-v2`
- Commit: `77ae27c27f87e776d0ea65b0ad06cad90d06bd61`

## Files Changed
| File | Change |
|---|---|
| `backend/runaway.py` | Added `LOOP_BUDGET_DEFAULTS`, `count_session_loops`, `detect_loop_budget_violation`, `populate_loop_count_for_run` |
| `backend/advisor.py` | Added `rule_loop_budget` rule using `Recommendation` shape |
| `backend/budgets.py` | Added `WARN_AT_PCT`, `STOP_AT_PCT`, `_find_automation_run_cap`, `evaluate_run_budget` |
| `backend/api.py` | Added `GET /runs/{run_id}/budget-status` endpoint |
| `backend/tests/test_loop_budget.py` | New file — 58 tests for loop budget functions |
| `backend/tests/test_budgets.py` | Extended with `TestRunLevelBudget` (12 tests) and `TestRunBudgetStatusAPI` (4 tests) |

## Acceptance Items

### 1. `pytest backend/tests/test_loop_budget.py backend/tests/test_budgets.py -q` passes
**SATISFIED**: 100 tests pass (58 in test_loop_budget.py + 42 additional in test_budgets.py). Full suite: 881 passed.

Key assertions verified:
- Synthetic run over cap reports `crossing_pr_number` and `over_budget=true`
- `warn` triggers at ≥75%, `stop` at ≥100%

### 2. TestClient `GET /runs/{run_id}/budget-status` returns required fields
**SATISFIED**: `TestRunBudgetStatusAPI` class in `test_budgets.py` tests:
- `pct_used`, `warn`, `stop`, `crossing_pr_number` all present in response
- 404 for non-existent run
- Over-budget scenario returns `over_budget=True` with correct `crossing_pr_number`
- Under-budget scenario returns `warn=False`, `stop=False`

### 3. Stop-report JSON is written and valid; advice text states advisory-only
**SATISFIED**: `test_stop_report_written_valid_json` and `test_stop_report_advisory_mentions_advises_only` in `TestRunLevelBudget` verify:
- Report file is valid JSON
- `advisory` field contains "cannot stop a live Claude Code run"
- `resume_strategy` field contains actionable guidance
- Report only written when warn threshold (≥75%) is crossed

### 4. `gh issue close 7 && gh issue close 12`; both show CLOSED
**SATISFIED**: Both issues closed successfully:
- Issue #7 (FR-006: Add loop budget and runaway prevention metrics) — CLOSED
- Issue #12 (FR-011: Add run-level budget guardrails) — CLOSED

## Implementation Details

### runaway.py — Loop counting
- `LOOP_BUDGET_DEFAULTS`: configurable thresholds dict (max_fix_cycles=2, max_code_reviewer_calls=1, max_runtime_minutes_per_pr=15.0, max_notional_cost_per_pr=6.00)
- `count_session_loops(conn, session_id)`: queries `command_events` for Task tool_use rows; `loop_count = code_reviewer_calls` (agent_name LIKE '%code-reviewer%', case-insensitive)
- `detect_loop_budget_violation(conn, session_id, runtime_minutes, notional_cost, thresholds)`: returns over_budget, violations list, loop_metrics, thresholds
- `populate_loop_count_for_run(conn, run_id)`: updates `pr_runs.loop_count` for all sessions in a run

### advisor.py — rule_loop_budget
- Pure function, reuses `Recommendation` TypedDict shape
- severity: `warning` for 1 violation, `critical` for ≥2
- `suggested_action` always includes "ClaudeTokenAdvisor advises only — it cannot stop a live Claude Code run"

### budgets.py — run-level evaluation
- `WARN_AT_PCT = 75.0`, `STOP_AT_PCT = 100.0`
- `_find_automation_run_cap(conn, repo)`: looks up matching `automation_run` budget rule (repo-specific first, then global)
- `evaluate_run_budget(conn, run_id, cap_dollars, orchestrator_dir)`: computes cumulative cost across pr_runs in pr_number order; finds first crossing PR; writes stop report JSON when warn triggered and `orchestrator_dir` is provided
- Stop report contains: `advisory` (advisory-only language), `resume_strategy`, `crossing_pr_number`

### api.py — GET /runs/{run_id}/budget-status
- Optional `cap_dollars` query param (override auto-lookup)
- Optional `write_report=False` query param (default off to avoid writing in tests)
- Returns 404 when run not found
- Returns: `run_id`, `pct_used`, `warn`, `stop`, `over_budget`, `crossing_pr_number`, `cap_dollars`, `current_spend`, `stop_report_path`, `note`

## Deviations
None. All acceptance criteria satisfied exactly as specified.

## Notes for PR8
- `pr_runs.loop_count` is populated by `populate_loop_count_for_run(conn, run_id)` — PR8 should call this to get loop data for efficiency scoring
- `evaluate_run_budget` returns `pct_used`, `warn`, `stop`, `crossing_pr_number` — usable as efficiency inputs
- `rule_loop_budget` in `advisor.py` is ready for integration into session evaluation flows
- The `LOOP_BUDGET_DEFAULTS` dict in `runaway.py` is the single source of truth for thresholds
