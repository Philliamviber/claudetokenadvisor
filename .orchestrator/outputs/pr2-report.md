# PR2 Audit Report — FR-002: PR Run Grouping

## Branch / SHA
Branch: `advisor-v2`
Commit: `7b72dad53b2e7fa4cc3eaada7a40d8405f146e3e`

## Files Changed
| File | Change |
|---|---|
| `backend/runs.py` | New — run reconstruction logic (348 lines) |
| `backend/api.py` | Added `GET /runs` and `GET /runs/{run_id}` routes |
| `backend/tests/test_runs.py` | New — 19 tests (330 lines) |

## Acceptance Items

### 1. `python -m pytest backend/tests/test_runs.py -q` passes with 20-PR fixture
**SATISFIED.** 19 tests pass. `TestReconstructRuns.test_20pr_fixture_one_run_20_children`
seeds 20 sessions (15-min spacing, same repo+branch), calls `reconstruct_runs()`,
asserts exactly 1 `runs` row with 20 `pr_runs` children.

### 2. TestClient `GET /runs` + `GET /runs/{run_id}` carry required fields
**SATISFIED.** `TestRunsAPI` class verifies:
- `GET /runs` → status 200, `runs` list, at least 1 item, `source=inferred` present
- `GET /runs/{run_id}` → 200, `run` dict + `pr_runs` list, each child has
  `notional_cost`, `total_tokens`, `runtime_minutes`, `pr_number`
- 404 on unknown run_id

### 3. Inferred path: `source='inferred'`, `flag_status='unknown'`
**SATISFIED.** `TestInferredPath` unit tests and `TestRunsAPI` confirm source/flag_status.
`_build_inferred_runs()` always sets `source='inferred'` and `flag_status='unknown'`.
No crash when `.orchestrator/` is absent (tested in `TestOrchestratorPath`).

### 4. `gh issue close 3`
**SATISFIED.** `gh issue view 3 --json state` returned `{"state":"CLOSED"}`.

## Full Test Suite
`702 passed, 1 warning` — no regressions (was 683 before PR2).

## Implementation Notes

### Orchestrator path
`backend/runs.py:_build_orchestrator_run()` reads `.orchestrator/prompts/prN.md` to
discover PR numbers and `.orchestrator/flags/*flagprN.md` to read flag status
(GREEN/RED/YELLOW). Assigns sessions to PRs by ordinal index within matching-repo sessions.
`run_id` is a deterministic SHA-1 of `orchestrator:{repo}:{run_start}`.

### Inferred path
`_build_inferred_runs()` groups non-lifecycle sessions by `(repo_name, git_branch)`,
then splits into runs when consecutive start-times are > 30 minutes apart.
Each session becomes one `pr_runs` row numbered by order.

### API routes
Reuse `_rows_to_list` helper from existing api.py. Routes are read-only GET endpoints
that query the `runs` / `pr_runs` tables populated by `reconstruct_runs()`.

## Handoff to PR3
`runs` / `pr_runs` rows now populated via `reconstruct_runs()`. PR3 should populate
`flag_status` more precisely (currently set from flag filename for orchestrator path,
or `'unknown'` for inferred path). PR3 can also set `status` per PR.
`review_score`, `loop_count`, `efficiency_score` remain None — filled by later PRs.
