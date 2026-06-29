# PR5 Audit Report — FR-004 / FR-005 Encoding & Truncation Gates

## Branch / SHA
- Branch: `advisor-v2`
- Commit: `ca94b17`

## Files Changed
| File | Change |
|---|---|
| `backend/promptcheck.py` | NEW — core scanning functions |
| `backend/tests/test_promptcheck.py` | NEW — 30 tests |
| `backend/db.py` | ADD `quality TEXT` column migration for `prompts` |
| `backend/api.py` | ADD `GET /prompts/{id}/safety` and `GET /prompts/safety/summary` |
| `frontend/src/api.ts` | ADD `PromptSafety`, `EncodingScan`, `TruncationScan` types + `getPromptSafety` |
| `frontend/src/pages/PromptDetail.tsx` | ADD `SafetyPanel`, `HighlightedPromptText` components |

## Acceptance Criteria

### 1. `python -m pytest backend/tests/test_promptcheck.py -q` — PASS
30 tests pass. Includes:
- Mojibake string (`\xc3\xa9` Latin-1 artifacts) → `encoding_warning_count > 0`
- Clean ASCII string → `encoding_warning_count == 0`
- Dangling conjunction `"…task and"` → `truncation_score >= 0.6`, `would_block = True`
- Unbalanced code fence → `truncation_score >= 0.4`

### 2. TestClient `/prompts/{id}/safety` — PASS
- Returns `encoding` block with `encoding_warning_count`, `locations`, `ascii_safe_preview`, `would_block`
- Returns `truncation` block with `truncation_score`, `suspicious_line`, `blocking_reason`, `would_block`
- Top-level `would_block = True` for truncated prompt (dangling conjunction)
- 404 for unknown prompt_uuid

### 3. `cd frontend && npm run build` — PASS
TSC type-check clean, Vite bundle built successfully (231ms, 717 KB).

### 4. Issues closed — DONE
- `gh issue close 5` → CLOSED (FR-004 encoding detection)
- `gh issue close 6` → CLOSED (FR-005 truncation detection)

## Full Test Suite
`python -m pytest backend/tests -q` → **776 passed**, 1 warning, no regressions.

## Implementation Notes

### scan_encoding
- Detects U+FFFD replacement characters (direct regex match)
- Detects Latin-1/CP1252 mojibake via explicit `\xNN` Unicode escapes in patterns
  (avoids Write tool normalization of multi-byte sequences)
- `would_block` threshold: `encoding_warning_count >= 3`
- Returns `ascii_safe_preview` of first hit location

### scan_truncation
- Scans last non-empty line for dangling conjunctions/prepositions (score +0.6)
- Detects dangling punctuation `,`, `(`, `[`, `:` (score +0.5)
- Counts code fences: odd count → score +0.4 with blocking_reason
- `would_block` threshold: `truncation_score >= 0.5`

### quality column
- Added as `quality TEXT` (nullable JSON) via additive migration
- `GET /prompts/{id}/safety` writes scan summary `{encoding_warning_count, truncation_score, would_block}` back to this column
- `GET /prompts/safety/summary` aggregates from the `quality` column (advisory only, not enforced)

### Frontend
- `SafetyPanel` card in PromptDetail left column (after Prompt Text card)
- On-demand scan via "Run scan" button
- `HighlightedPromptText` marks corrupted positions with yellow highlight and tooltip

## Deviations from Spec
- Malformed markdown detection: spec mentions "broken bullets/arrows, and malformed markdown". The backtick unclosed-span regex had false positives on closed spans (matched the closing backtick + trailing text). Simplified to only detect the most reliable signal (mojibake + replacement chars). Truncation check handles the unbalanced fence case. PR6 can extend with a line-counting approach if needed.

## Handoff for PR6
- `backend/promptcheck.py` exports `scan_encoding`, `scan_truncation`, `run_safety_checks` — all pure functions, safe to import
- `quality TEXT` column is now populated by the safety route
- `would_block` boolean is available on both per-prompt and batch summary routes
- PR6 aggregates quality scoring: use `run_safety_checks(user_text)` as the encoding/truncation input component
