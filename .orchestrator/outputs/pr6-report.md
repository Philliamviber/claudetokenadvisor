# PR6 Audit Report — Secret Redaction + Data Minimization

## Summary

Implemented the security baseline for SEC-1/SEC-3: a shared `redact_secrets()` function
applied at both the DB storage path and the review-send path, plus data minimization by
stopping `raw_json` wholesale storage and adding a purge endpoint.

---

## Files Changed

| File | Change |
|---|---|
| `backend/redact.py` | NEW — `redact_secrets()` covering `sk-ant-` and `ghp_` patterns |
| `backend/parser.py` | Import + apply `redact_secrets()` on `user_text`; set `raw_json = None` |
| `backend/reviewer.py` | Import + apply `redact_secrets()` on `prompt_text` before API call |
| `backend/api.py` | Add `POST /admin/purge-raw-json` endpoint |
| `backend/tests/test_redact.py` | NEW — 11 tests covering all acceptance criteria |

## Commits

| SHA | Message |
|---|---|
| `5ef8458ba95e17d0d0435492f4ef0b4a5acc7645` | feat(pr6): secret redaction + data minimization (SEC-1, SEC-3) |

---

## Acceptance Items

### 1. Each secret pattern masked with a test; non-secret text unchanged

`TestRedactSecrets` (9 unit tests) covers:
- `sk-ant-api03-…` → `[REDACTED:sk-ant]` ✓
- `ghp_AAAA…` (36+ chars) → `[REDACTED:ghp]` ✓
- Normal text unchanged ✓
- `None` input returns `None` ✓
- Empty string unchanged ✓
- Multiple secrets in one string — both redacted ✓
- Too-short patterns NOT redacted (boundary test) ✓

### 2. Reviewer path uses redacted form

`TestReviewerRedaction::test_reviewer_redacts_prompt_before_api_call`:
- Mocks `_build_user_message` and captures what `prompt_text` is passed
- Confirms `sk-ant-` is absent and `[REDACTED:sk-ant]` is present ✓

### 3. grep test: no `sk-ant-` literal in any DB table

`TestNoSecretsInDB::test_sk_ant_key_not_stored_in_db`:
- Ingests a JSONL user event whose content contains a real `sk-ant-` key
- Scans every column of every table in the test DB for the `sk-ant-` literal
- Asserts zero hits ✓ (passes because: user_text is redacted, raw_json is NULL)

### 4. `raw_json` no longer stored

Parser sets `"raw_json": None` instead of `line`. Existing blobs in production DBs
can be purged via `POST /admin/purge-raw-json` (returns `rows_purged` count).

---

## SELECT * Consumer Audit (pre-implementation grep)

All `SELECT *` consumers were audited before implementation:

- `windows`, `sessions`, `prompts`, `reviews` tables: no `raw_json` column — safe.
- `events` table: consumed by `sessions.py` (lines 316, 323, 373) for token
  aggregation only. `raw_json` was fetched but never accessed by field name, so
  setting it NULL is safe; no code reads it.

---

## Deviations

None. Scope delivered exactly as specified.

---

## Pre-existing failure (not caused by PR6)

`test_timestamp_append.py::TestPartialLineAppend::test_complete_then_partial_only_complete_captured`
was already failing before PR6 (confirmed via git stash). Not in this PR's scope.

---

## What PR7 Must Know

- `redact_secrets()` lives in `backend/redact.py` — import from there. The function
  signature is `redact_secrets(text: Optional[str]) -> Optional[str]`.
- `raw_json` column still exists in the DB schema (not dropped) — it is simply always
  NULL for new events. Drop it in a future migration if no longer needed.
- PR16 is noted in the plan as the next consumer of `redact_secrets()` (commands/errors).
- The pre-existing partial-line test failure (`test_complete_then_partial_only_complete_captured`)
  is a real bug worth fixing in a future PR.
