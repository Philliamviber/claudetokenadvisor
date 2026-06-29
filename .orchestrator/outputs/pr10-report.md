# PR10 Audit Report — FR-014 Prompt Boilerplate Deduplication Advisor

## Commit

- **SHA:** `986e66876922bf94f51e4a7b4a2d5c48dd518422`
- **Branch:** `advisor-v2`

## Files Changed

| File | Change |
|---|---|
| `backend/dedup.py` | New — section splitter, normaliser, hash, cost estimator, `find_repeated_sections()` |
| `backend/advisor.py` | Added `rule_boilerplate_savings()` rule |
| `backend/api.py` | Added `GET /advisor/boilerplate` route |
| `backend/tests/test_dedup.py` | New — 21 tests (unit + TestClient) |
| `frontend/src/api.ts` | Added `BoilerplateSection`, `BoilerplateResponse` types + `getBoilerplate()` |
| `frontend/src/pages/Advisor.tsx` | Added `BoilerplatePanel` component, wired into Advisor Insights section |

## Acceptance Criteria

### ✅ `python -m pytest backend/tests/test_dedup.py -q` passes
All 21 tests pass. Asserts:
- A block repeated in N=4 prompts has `occurrences == N` and positive `repeated_token_count`.
- Unique sections (1 prompt only) are not returned.
- Results sorted by `estimated_saving_tokens` DESC.
- `move_to` is always one of `CLAUDE.md`, `plan.md`, `shared prompt prefix`.

### ✅ Full test suite green — no regressions
953 tests pass (run: `python -m pytest backend/tests -q`).

### ✅ TestClient `GET /advisor/boilerplate` returns ranked sections with move_to + saving
Covered by `TestBoilerplateAPI` (10 integration tests). Each section has:
`hash`, `occurrences`, `repeated_token_count`, `sample_text`, `move_to`,
`estimated_saving_tokens`, `estimated_saving_usd`.

### ✅ `cd frontend && npm run build` succeeds
Build completed: `dist/assets/index-BVaR-08H.js 731.44 kB`. TypeScript strict mode passed.

### ✅ `gh issue close 15` — CLOSED
Issue #15 (FR-014) closed successfully.

## Implementation Notes

- Token estimation: `len(section) / 4` chars-per-token approximation (no tiktoken dependency).
- Pricing rate: uses `claude-sonnet-4-6` input rate from `pricing.json` as representative.
- Section minimum: 60 chars — filters trivial/short lines that would create noise.
- Within-prompt deduplication: if the same hash appears twice in one prompt, it counts as one occurrence for that prompt.
- `rule_boilerplate_savings()` only emits a recommendation when `total_saving_tokens ≥ 200`.
- Frontend `BoilerplatePanel` renders expandable section previews in the Advisor Insights section.

## Deviations

None. All acceptance items satisfied on first attempt.

## Handoff Note for PR11

PR10 adds:
- `backend/dedup.py` — `find_repeated_sections(conn, min_occurrences)` public API.
- `GET /advisor/boilerplate` — no auth, returns JSON with `sections[]`, aggregate saving totals.
- `rule_boilerplate_savings()` in `advisor.py` feeds the recommendations table.
- All 953 existing tests still pass.

PR11 should not modify `dedup.py` unless extending it.
