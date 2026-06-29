# PR14 Audit Report — Drag-in prompt live scorer (closes #17)

## Summary

Implemented `POST /score-draft` endpoint, `score_draft_text()` reviewer helper,
test suite, frontend API client types, and a "Score a Draft" card on the Advisor
page.

## Commits

| SHA | Message |
|-----|---------|
| `37829426e02150252453f4d798be7ffd41df9fd9` | feat(pr14): add POST /score-draft, live prompt scorer UI, and tests (closes #17) |

## Files Changed

| File | Change |
|------|--------|
| `backend/api.py` | Added `ScoreDraftRequest` Pydantic model + `POST /score-draft` route |
| `backend/reviewer.py` | Added `score_draft_text()` — AI review without DB persistence |
| `backend/tests/test_score_draft.py` | New — 19 tests (deterministic-only path, shape, validation, quality) |
| `frontend/src/api.ts` | Added `ScoreDraftAiReview`, `ScoreDraftResult` types + `scoreDraft()` helper |
| `frontend/src/pages/Advisor.tsx` | Added `ScoreDraftCard` component at top of Advisor page |

## Acceptance Items

### 1. `python -m pytest backend/tests/test_score_draft.py -q` passes
**SATISFIED.** 19 tests pass. Asserts that `POST /score-draft` with no API key
returns `deterministic_score` (int), `checks` (dict with all 8 keys), `ai_review: null`,
and no error.

### 2. TestClient `POST /score-draft` with sample text returns numeric `deterministic_score` and `suggested_rewrite`
**SATISFIED.** `test_deterministic_score_is_integer` and
`test_suggested_rewrite_falls_back_to_deterministic` confirm both fields.

### 3. `cd frontend && npm run build` succeeds
**SATISFIED.** Build completed in 227ms with 646 modules transformed, no TypeScript errors.
The "Score a Draft" card renders on Advisor page with textarea, model selector (Sonnet/Opus/Haiku),
Score button, check map grid, issues list, and suggested rewrite block.

### 4. `gh issue close 17` — shows CLOSED
**SATISFIED.** Issue #17 closed: "drag in prompts to validate their effectiveness".

## Design Decisions

- `score_draft_text()` in `reviewer.py` reuses `_get_client()`, `_build_user_message()`,
  and `_parse_json_response()` without the `_save_review()` call — no DB write for draft scoring.
- `suggested_rewrite` is a single consolidated field: prefers AI's first `rewrite_suggestions`
  entry; falls back to first deterministic suggestion when no key is configured.
- API key absence degrades cleanly: `ai_review: null`, `suggested_rewrite` from deterministic
  suggestions.
- Secrets are redacted via `redact.py` before the external AI call; deterministic checks run
  on raw text (no external call so no need to redact).
- Test `test_prompt_text_not_persisted` confirms nothing is written to the `prompts` table.

## Precondition Check

- PR6 green (`promptcheck.score_quality`): confirmed — `test_score_draft.py` imports and uses it.
- `reviewer.py` importable: confirmed — `score_draft_text` added without breaking existing imports.
- pytest green before: 983 existing tests passed before this PR.
- pytest green after: 1002 tests pass (983 existing + 19 new).

## Handoff

This is the final PR (PR14) in the v6.0 plan. All 17 issues are resolved.
No next PR to hand off to.
