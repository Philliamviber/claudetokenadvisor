# PR4 Audit Report — Subagent Token Attribution Fix (BUG-2)

## Summary

Implemented BUG-2 (CTA-007): subagent token rollup across separate
`agent-*.jsonl` files.  Subagent events are now stitched into their parent
session's prompts using file-path linkage, so every parent prompt's total
reflects real subagent spend.

---

## Files Changed

| File | Change |
|---|---|
| `backend/db.py` | Added `has_subagents`/`subagent_fanout` columns to DDL; `_run_migrations()` adds them idempotently on existing DBs; `upsert_prompt` updated to persist them |
| `backend/sessions.py` | Added `extract_parent_session_id()`, `_build_subagent_map()`, `_build_subagent_map_from_db()`, `_invert_map()`; modified `build_prompts`, `rebuild_all`, `incremental_rebuild` |
| `backend/tests/test_subagent.py` | New file — 23 tests across 4 test classes |

**Commit SHA:** `4e68fc1`

---

## Linkage Mechanism

Primary: **file-path regex** matching
`.../<parent-uuid>/subagents/agent-N.jsonl`.

`_SUBAGENT_PATH_RE` extracts the parent session UUID from `events.file_path`
for any event with `is_sidechain=1`.  This is the linkage confirmed by PR1's
audit as "high reliability — always present, structural".

`events.parent_uuid` is stored but its turn-level semantics are not relied
upon here (path-based session linkage is sufficient for the PR4 acceptance
criteria; turn-level precision is a future refinement).

---

## How Each Acceptance Item is Satisfied

### 1. Cross-session fixture: subagent tokens attributed to correct parent prompt

`TestRebuildAllSubagents::test_subagent_tokens_in_parent_prompt`:

- Parent session `PARENT_UUID` with user event `u1` + assistant `a1`
  (input=100, output=50)
- Subagent session `SUB_UUID_A` with file path
  `.../<PARENT_UUID>/subagents/agent-0.jsonl`, assistant `sa1`
  (input=200, output=100)
- After `rebuild_all()`: `prompts.total_input_tokens == 300`,
  `prompts.total_output_tokens == 150`
- `subagent_input_tokens == 200`, `subagent_output_tokens == 100`
- No prompt created for `su1` (sidechain user event is not a prompt starter)

### 2. Parent prompt total = sum of its turns including rolled-up subagents

`TestBuildPromptsWithSubagents::test_parent_total_equals_direct_plus_subagent`:

- Parent assistant: input=300, output=150, cache_read=50
- Subagent assistant: input=400, output=200, cache_read=100
- Asserts `total_input == 700`, `total_output == 350`, `total_cache_read == 150`
- Asserts `subagent_input == 400`, `subagent_output == 200`

### 3. has_subagents / subagent_fanout columns

- `test_has_subagents_set`: `has_subagents == 1` when subagents present
- `test_subagent_fanout_set`: `subagent_fanout == 1` for one subagent session
- `TestBuildPromptsWithSubagents::test_fanout_two_subagents`: `subagent_fanout == 2`
  for two distinct subagent sessions

### 4. Incremental rebuild

`TestIncrementalRebuildSubagents::test_incremental_attributes_subagent_to_parent`:
- All events inserted; `incremental_rebuild(subagent_events)` called
- Expand logic adds parent session to the rebuild set
- Resulting prompt has `total_input_tokens == 300`, `has_subagents == 1`

---

## Design Decisions

**Why file-path linkage over `parentUuid`**:  
The PR1 audit confirmed path-based linkage is "always present, structural".
`parentUuid` has unconfirmed null semantics on sidechain events.  Path
extraction is deterministic and requires no DB value trust.

**Sidechain user events skipped as prompt starters**:  
`build_prompts` outer loop now checks `or ev.get("is_sidechain")`.  Subagent
user events are auto-generated orchestrator inputs, not human prompts.  They
were previously processed as spurious prompt rows (now correctly suppressed).

**CC sessions unchanged**:  
The `sessions` table retains one row per `session_id`, including subagent
sessions.  Only the `prompts` rollup is corrected.  This is consistent with
the plan: `sessions` = per-file aggregation; `prompts` = per-human-turn
attribution.

**Additive migration is idempotent**:  
`_run_migrations()` uses `PRAGMA table_info(prompts)` before each
`ALTER TABLE` — safe on both new DBs (columns already in DDL) and the live
`advisor.db` (columns added once).

**No regression in prior tests**:  
All 94 tests pass: 71 pre-existing + 23 new.

---

## Deviations

None. Scope strictly limited to BUG-2 / CTA-007.

---

## PR5 Must Know

- `has_subagents` and `subagent_fanout` columns are now live in `prompts`
- `extract_parent_session_id(file_path)` is the public linkage utility;
  importable from `backend.sessions`
- `incremental_rebuild` now returns `sessions` = count of **non-subagent**
  sessions rebuilt (i.e. parent sessions touched), not total touched IDs
- PR5 (repo_name + context_tokens_estimate) is independent of PR4 — only
  PR2 green is required as its gate; no conflicts expected
