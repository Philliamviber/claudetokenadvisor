# PR12 Audit Report — FR-015: Redflag-first failure reporting

## Commit

- **Branch:** advisor-v2
- **SHA:** 0fce1c4703bf4fc5a7a7d742f674e69c4bc2cf36
- **Message:** feat(pr12): add FR-015 redflag-first failure reporting (closes #16)

## Files Changed

| File | Change |
|---|---|
| `backend/failures.py` | New — core failure extraction module |
| `backend/api.py` | Added `GET /runs/{run_id}/failures` route |
| `backend/tests/test_failures.py` | New — 22 tests |
| `frontend/src/api.ts` | Added `FailureEntry`, `RunFailuresResponse` types and `getRunFailures` helper |
| `frontend/src/pages/Timeline.tsx` | Added `FailuresPanel` component rendered above TimelineChart |

## Acceptance Items

### 1. `python -m pytest backend/tests/test_failures.py -q` passes
**Satisfied:** 22 tests pass. Full suite: 975 passed (up from 953), no regressions.

### 2. TestClient `GET /runs/{run_id}/failures` returns redflag-first entries
**Satisfied:** `TestFailuresAPI` class in `test_failures.py` exercises the full
TestClient path. Monkeypatches `backend.config.REPO_ROOT` so the endpoint reads
temp flag files. Verified:
- entries are redflag-first (ORDER BY status CASE in SQL)
- each entry has `one_line_reason`, `recommended_action`, `session_id`, `pr_run_id`
- `run_summary.redflags` lists every red-flag pr_number

### 3. `cd frontend && npm run build` succeeds
**Satisfied:** `tsc -b && vite build` completed in ~232ms with no errors.

### 4. `gh issue close 16` shows CLOSED
**Satisfied:** `gh issue view 16 --json state` returns `"CLOSED"`.

## Implementation Notes

- **`backend/failures.py`**: `get_run_failures(conn, run_id, orchestrator_dir=None)` queries
  `pr_runs` WHERE `status IN ('redflag', 'blocked', 'failed')`, reads the flag file body
  from `orchestrator_dir/flags/`, and extracts:
  - `one_line_reason`: first substantive line after `STATUS:` (up to 200 chars)
  - `recommended_action`: line starting with known action prefix (`human decision:`, `action:`,
    etc.) or falls back to the last substantive line
- **No schema change required**: reads from existing `pr_runs.status` and `pr_runs.flag_status`
  columns; flag file bodies are read at query time from the filesystem
- **Test isolation**: `monkeypatch.setattr(backend.config, "REPO_ROOT", tmp_path / "myrepo")`
  redirects the lazy `from .config import REPO_ROOT` inside `get_run_failures`; unit tests
  pass `orchestrator_dir` explicitly
- **Frontend**: `FailuresPanel` only renders when `failures.failures.length > 0`; links to
  `/prompts?session_id=...` for drill-down; fetched in parallel with `getRunDetail`

## Deviations

None. All acceptance items satisfied as specified.

## Notes for PR13

- `backend/failures.py` and `GET /runs/{run_id}/failures` are stable and ready for use
- The `FailuresPanel` appears above the Gantt chart in `Timeline.tsx`; PR13 may build
  additional run-view panels in the same pattern
- 975 tests green; additive-only changes, no schema modifications
