# PR16 Audit Report — tool_use / tool_result extraction

## Commit
- SHA: `7258fd5`
- Branch: `advisor-v2`
- Message: `feat(pr16): tool_use/tool_result extraction — command_events + artifacts (CTA-PR16)`

## Files Changed
| File | Change |
|---|---|
| `backend/parser.py` | Added `_extract_tool_uses`, `_extract_tool_errors`, `_normalize_error_sig`; wired into `_parse_line` and `parse_file` |
| `backend/db.py` | Added `upsert_command_event`, `upsert_artifact`, `update_command_event_error`; DDL for `command_events` and `artifacts` tables |
| `backend/tests/test_pr16.py` | 31 tests covering unit extraction logic + fixture round-trip |
| `backend/tests/fixtures/session_tools.jsonl` | 6-event fixture (2 assistant, 4 user) exercising all tool types |

## Acceptance Criteria

### `command_events` + `artifacts` populate from a fixture
- `TestFixtureRoundTrip::test_command_events_populated` — 3 rows (Bash×2, Task×1) ✅
- `TestFixtureRoundTrip::test_artifacts_populated` — 2 rows (Edit×1, Write×1) ✅
- `TestFixtureRoundTrip::test_artifact_file_paths_stored` — exact paths verified ✅

### `agent_name` resolved from `Task`
- `TestFixtureRoundTrip::test_agent_name_resolved` — `agent_name = "code-reviewer"` for `tool_use_id = "tool_task_01"` ✅

### Additional verified behaviours
- Bash commands are redacted via `redact_secrets` before DB storage ✅
- `is_error=true` tool_result back-links via `tool_use_id`, stores `error_text` + normalized `error_sig` ✅
- Non-error tool_results leave `is_error = 0` ✅
- `session_id` propagated to both `command_events` and `artifacts` ✅
- Events table count unaffected (6 events) ✅
- All 31 tests pass in 0.72 s ✅

## Deviations
None. Implementation was present in the working tree (staged but uncommitted). This PR committed and verified it.

## Notes for PR17
- `command_events(is_error, error_sig)` is ready for runaway Bash detection queries.
- `artifacts(artifact_type, file_path)` supports cost-per-artifact and typed ROI.
- `command_events(agent_name)` from Task blocks feeds full risk scoring.
- `_normalize_error_sig` de-duplication is capped at 200 chars — PR17 may want to GROUP BY `error_sig` for frequency-based risk elevation.
- No schema migrations required for PR17 from the PR16 additions; tables were created fresh in DDL.
