# PR14 Audit Report — Subagent Multiplier + Fan-out Analytics

## Gate Check
PR4 green flag confirmed at `.orchestrator/flags/greenflagpr4.md` (SHA 4e68fc1).
Subagent attribution (`has_subagents`, `subagent_fanout`, `subagent_input_tokens`, `subagent_output_tokens`) verified present in `prompts` table.

## Commit
SHA: 951f7e5
Branch: advisor-v2

## Files Changed
| File | Change |
|------|--------|
| `backend/api.py` | Added `GET /prompts/{uuid}/fanout` endpoint (~130 lines) |
| `frontend/src/api.ts` | Added `FanoutSubagent`, `FanoutTreeNode`, `FanoutWarning`, `PromptFanout` types + `getPromptFanout()` helper |
| `frontend/src/pages/PromptDetail.tsx` | Added `FanoutPanel` + `FanoutTreeView` components; loads fanout data in parallel with prompt detail |
| `backend/tests/test_fanout.py` | 10 new tests (new file) |

## Acceptance Items

### Multiplier matches hand-computed fixture
- Fixture: parent direct cost = $0.001, subagent A = $0.002, subagent B = $0.001
- Expected multiplier = 0.004 / 0.001 = **4.0**
- `TestFanoutMultiplier::test_multiplier_matches_fixture` passes and asserts `abs(data["multiplier"] - 4.0) < 0.01`

### Tree renders parent→children
- `TestFanoutTree::test_tree_structure` asserts `tree.id == PARENT_UUID`, `tree.children` has 2 entries with labels "Agent 0" and "Agent 1"
- `TestFanoutTree::test_child_costs_sum_to_subagent_total` confirms child cost sum = subagent_total_cost

### Warnings fire at thresholds
| Threshold | Test | Result |
|-----------|------|--------|
| multiplier < 2.0 → no warning | `test_no_warning_below_threshold` | PASS |
| multiplier ≥ 2.0 → medium | `test_medium_warning_at_2x` | PASS |
| multiplier ≥ 3.0 → high | `test_high_warning_at_3x` | PASS |
| fanout ≥ 5 → warning | `test_high_fanout_warning` | PASS |

## Test Results
```
10 passed, 0 failed (test_fanout.py)
551 passed, 1 failed (full suite — pre-existing failure in test_timestamp_append.py::TestPartialLineAppend::test_complete_then_partial_only_complete_captured, confirmed pre-existing by git stash verification)
```

## Frontend
- `FanoutPanel` shown full-width above the 2-column grid only when `has_subagents` is true
- Multiplier badge: green (< 2×), amber (≥ 2×), red (≥ 3×)
- Per-subagent horizontal cost bars proportional to `cost_pct`; parent-direct bar shown in grey below
- Fan-out tree collapsible (hidden by default to avoid clutter on no-subagent prompts)
- TypeScript compiles with zero errors (`npx tsc --noEmit`)

## API Contract (for PR15)
```
GET /prompts/{prompt_uuid}/fanout
→ {
    prompt_uuid, has_subagents, fanout_count,
    total_cost, parent_only_cost, subagent_total_cost,
    multiplier,          # null when parent_only_cost == 0; 1.0 when no subagents
    per_subagent: [{sub_session_id, file_path, label, input_tokens, output_tokens, notional_cost, turn_count, cost_pct}],
    tree: {id, label, notional_cost, parent_only_cost, children: [...]},
    warnings: [{level: "medium"|"high", message}]
  }
```

## Deviations
None — scope implemented exactly as specified.

## Notes for PR15 (cost-side ROI)
- `multiplier` is the key ROI signal: if multiplier > 2.0, sub-agents more than doubled the cost
- `parent_only_cost` = what the prompt would have cost with no sub-agents (baseline for ROI)
- `subagent_total_cost` = the marginal cost attributable to agent fan-out
- All values are notional (no LLM calls); deterministic

## Notes for PR16 (typed agent labels)
- Currently uses file-path `agent-N` as label ("Agent 0", "Agent 1")
- PR16 can replace `_agent_label()` in `api.py` with richer type labels once typed agent metadata is available
