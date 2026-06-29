# PR3 Audit Report — FR-009: Outcome Tracking for PR Sessions

## Commit

SHA: `6c8aca980ec8001c52121729f7e4a3ba467dbc3d`
Branch: `advisor-v2`

## Files Changed

| File | Change |
|------|--------|
| `backend/runs.py` | Replaced `_read_flag_status` with `_parse_flag_file`; added `_STATUS_LINE_RE` and `_BLOCKING_MARKERS`; updated `_build_orchestrator_run` to use new status mapping |
| `backend/api.py` | Updated `GET /runs/{run_id}` to compute and return `outcomes` block (counts by status, cost_per_successful_pr, cost_per_failed_pr) |
| `backend/tests/test_outcomes.py` | New: 19 tests covering flag parser, integration, and API |
| `frontend/src/api.ts` | Added `PrRun`, `OrchestratorRun`, `RunDetail` types; `getRuns`, `getRunDetail` helpers |
| `frontend/src/pages/Sessions.tsx` | Added Runs panel with expandable run detail, `StatusBadge` component |

## Acceptance Items

### 1. `python -m pytest backend/tests/test_outcomes.py -q` passes including missing-flag-file case
**SATISFIED** — 19 tests pass including:
- `TestParseFlagFile::test_missing_file_returns_unknown` — missing flag dir returns `('unknown', 'unknown')`
- `TestParseFlagFile::test_empty_file_returns_unknown` — empty file returns `('unknown', 'unknown')`
- `TestParseFlagFile::test_malformed_first_line_returns_unknown`
- Full integration: green→success, red→redflag, missing→unknown

### 2. TestClient `GET /runs/{run_id}` returns per-PR `status` in {success, redflag, blocked, unknown} and non-null cost_per_successful_pr when at least one green PR exists
**SATISFIED** — tests:
- `TestOutcomesAPI::test_pr_status_in_response`
- `TestOutcomesAPI::test_cost_per_successful_pr_non_null_when_green_exists`
- `TestOutcomesAPI::test_cost_math_correct`

### 3. `gh issue close 10`; state is CLOSED
**SATISFIED** — issue #10 closed and confirmed via `gh issue view 10 --json state` → `{"state":"CLOSED"}`.

### 4. No regressions
**SATISFIED** — Full suite: 721 passed, 0 failed.

## Implementation Details

### Flag-file parser (`_parse_flag_file`)
- Globs `*flagpr{N}.md` in flags dir, validates filename against `_FLAG_RE`
- Reads first line of file content (not just filename) as authoritative
- `STATUS: GREEN` → `('GREEN', 'success')`
- `STATUS: RED` → `('RED', 'redflag')`
- `STATUS: BLOCKED/HALT/STOP` → `('unknown', 'blocked')`
- Missing file / empty / no STATUS line → `('unknown', 'unknown')`
- All file errors caught; tolerant of OSError

### Status mapping
`pr_runs.flag_status`: raw value from first line word (GREEN/RED/unknown)
`pr_runs.status`: semantic outcome (success/redflag/blocked/unknown)
Inferred-path runs retain `status='done'` (unchanged — no flag files for inferred).

### Outcome metrics in API
`GET /runs/{run_id}` response now includes:
```json
{
  "outcomes": {
    "counts": {"success": N, "redflag": N, "blocked": N, "unknown": N},
    "cost_per_successful_pr": X.XX or null,
    "cost_per_failed_pr": X.XX or null
  }
}
```

### Frontend
- `StatusBadge` component: green/red/yellow/gray coloring
- Runs panel on Sessions page: expandable per-run detail with PR status badges and cost-per-outcome rollups

## Deviations
None.

## Notes for PR4
- `pr_runs.status` values are now `success | redflag | blocked | unknown` (not `done`)
- Inferred-path runs still produce `status='done'` for their pr_runs (no flag files available)
- `_parse_flag_file` replaces `_read_flag_status` entirely — no backward-compat wrapper
- PR8 can use `status` directly as an efficiency input as planned
