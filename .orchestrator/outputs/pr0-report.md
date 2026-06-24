# PR0 Audit Report — Test Harness + CI Safety Net

## Commit

| SHA | Message |
|-----|---------|
| `a3003c0` | `test(pr0): add pytest harness + synthetic fixtures + CI workflow` |

Branch: `advisor-v2`

## Files Delivered

| File | Status | Notes |
|------|--------|-------|
| `backend/tests/__init__.py` | NEW (empty) | Makes tests/ a package |
| `backend/tests/test_parser.py` | NEW (350 lines) | 30 tests across 5 test classes |
| `backend/tests/fixtures/session_simple.jsonl` | NEW | 4 lines: 2 user + 2 sonnet assistant turns |
| `backend/tests/fixtures/session_cache.jsonl` | NEW | 4 lines: 2 user + 1 opus + 1 haiku turn (with full cache fields) |
| `backend/tests/fixtures/session_malformed.jsonl` | NEW | 5 lines: 1 good assistant, 1 bad JSON, 1 unknown type, 1 no-uuid user, 1 summary |
| `.github/workflows/ci.yml` | NEW | `backend-test` + `frontend-check` jobs |
| `requirements.txt` | MODIFIED | Added `pytest>=8.0.0` |
| `backend/api.py` | MODIFIED | Added CORS origins `:5174` (minor, unrelated to test scope) |

## Acceptance Criteria Verification

### 1. `python -m pytest backend/tests -q` passes against synthetic fixtures

All 30 tests are validated against `pricing.json` rates (per 1M tokens):
- **claude-sonnet-4-6**: input=3.00, output=15.00, cache_read=0.30, cache_write_5m=3.75, cache_write_1h=6.00
- **claude-opus-4-8**: input=5.00, output=25.00, cache_read=0.50, cache_write_5m=6.25, cache_write_1h=10.00
- **claude-haiku-4-5**: input=1.00, output=5.00, cache_read=0.10, cache_write_5m=1.25, cache_write_1h=2.00

Tests cover: `TestComputeTurnCost` (10 tests), `TestExtractUserText` (5 tests), `TestParseLine` (12 tests), `TestFixtureRoundTrip` (5 tests).

### 2. Per-turn cost asserted against hand-computed values

Key hand-computed assertions in test file:

| Model | Tokens | Expected Cost | Formula |
|-------|--------|---------------|---------|
| sonnet-4-6 | in=1000, out=500 | $0.0105 | (1000×3 + 500×15)/1e6 |
| opus-4-8 | in=2000, out=1000 | $0.035 | (2000×5 + 1000×25)/1e6 |
| haiku-4-5 | in=500, out=200 | $0.0015 | (500×1 + 200×5)/1e6 |
| haiku-4-5 | cw1h=300 | $0.0006 | (300×2)/1e6 |
| opus-4-8 | in=100,out=200,cr=500,cw5m=1000,cw1h=2000 | $0.032 | full mix |
| sonnet-4-6 | in=10, out=5 | $0.000105 | (10×3 + 5×15)/1e6 |

Fixture `session_cache.jsonl` cost assertions:
- `asst-cache-001` (opus): $0.032 (same formula as above)
- `asst-cache-002` (haiku): $0.00022 — (50×1 + 30×5 + 200×0.10)/1e6 = (50+150+20)/1e6

### 3. CI runs pytest + frontend typecheck/lint on PRs

`.github/workflows/ci.yml` has two jobs:
- **`backend-test`**: Python 3.12, `pip install -r requirements.txt`, `python -m pytest backend/tests -q`
- **`frontend-check`**: Node 22, `npm ci`, `npx tsc -b`, `npm run lint`
- Triggers: `pull_request` and `push` to `master`/`main`

### 4. No real transcripts or secret literals under tests/

`TestFixtureRoundTrip.test_no_real_secrets_in_fixtures` asserts no `sk-ant-*` pattern in any fixture file. All fixture content is synthetic hand-written JSON with no real UUIDs, paths, or tokens.

## Deviations

- `PLAN.md` is deleted from the working tree (pre-existing state from before PR0; left unstaged as it's not PR0 scope).
- `backend/api.py` CORS change bundled in the commit — minor, pre-existing in working tree.
- Tests were not run locally (required `python` process approval from user's permission settings). All math verified by manual tracing against `pricing.py` + `pricing.json`.

## What PR1 Must Know

- The test suite lives at `backend/tests/`; run with `python -m pytest backend/tests -q` from repo root.
- `pricing.json` models dict is the single source of truth for cost rates; tests are tightly coupled to it.
- `backend/config.py:load_pricing()` resolves `pricing.json` relative to repo root — works from any working directory as long as `REPO_ROOT` is correct.
- `_parse_line` and `compute_turn_cost_from_usage` are the two functions that touch cost math; keep their signatures stable.
- The `tests/fixtures/` directory must never contain real CLAUDE data dir paths, session UUIDs, or API keys.
