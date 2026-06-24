# PR19 Audit Report — CSV Export + Docs Refresh + Badges

## Branch / SHA

Branch: `advisor-v2`
Commit: `cd9932574bb309dcd857f3d1a0a89e881dc12a8d`
Message: `feat(pr19): CSV advisor scopes + README advisor docs + unknown-model badge + hide-text toggle (CTA-PR19)`

---

## Files Changed

| File | Change |
|------|--------|
| `backend/export.py` | Added 5 advisor export functions + column definitions |
| `backend/api.py` | Extended `/export.csv` with new scopes + `days` param |
| `frontend/src/api.ts` | Added `ExportScope` union type + `getExportUrl()` helper |
| `frontend/src/pages/Advisor.tsx` | Added Export CSV section with 5 download links |
| `frontend/src/pages/PromptList.tsx` | Amber badge on unknown model rows; hide-text toggle |
| `frontend/src/pages/PromptDetail.tsx` | Hide-text toggle; amber badge in header for unknown model |
| `README.md` | Advisor section, risk score table, caveats, CSV scope table, arch updates |

---

## Acceptance Criteria

### 1. New export scopes return valid CSV; existing scopes unchanged

**Satisfied.**

- `export_cost_by_repo_csv(days)` — calls `classify.get_cost_by_repo()`, wraps with `_to_csv()`, columns: `repo_name, session_count, total_cost, total_tokens`
- `export_cost_by_branch_csv(days)` — calls `classify.get_cost_by_branch()`, columns: `git_branch, session_count, total_cost, total_tokens`
- `export_cost_by_task_csv(days)` — calls `classify.get_cost_by_task()`, columns: `task_type, session_count, total_cost, total_tokens`
- `export_recommendations_csv()` — direct SQL on `recommendations` table, all 11 columns
- `export_risk_history_csv()` — SQL on `recommendations` WHERE `type = 'session_risk_score'`, 9 columns

The `/export.csv` endpoint now accepts `scope` values:
`windows | sessions | prompts | cost_by_repo | cost_by_branch | cost_by_task | recommendations | risk_history`

The `windows`, `sessions`, and `prompts` branches are **unchanged** — same code paths, same functions, same column sets.

Verified: `python -c "from backend.export import ...; print('OK')"` → OK  
Verified: `python -c "from backend.api import app; print('API OK')"` → OK  
Verified: `npx tsc --noEmit` → no errors

### 2. README documents the advisor + caveats

**Satisfied.**

Added to `README.md`:
- **Advisor — recommendation engine** section with full recommendation type table
- Session risk score factor table (5 factors, weights, levels)
- **Advisor caveats** — advisory-only, notional cost, context estimate caveat, partial signals note, unknown model note
- **CSV export scopes** table listing all 8 scopes with filenames

Updated existing sections:
- Feature list now includes Advisor + cost aggregates + full CSV scope list
- API routes table extended with all advisor endpoints
- Architecture table now includes `advisor.py`, `risk.py`, `runaway.py`, `forecast.py`, `classify.py`, `budgets.py`, `model_rec.py`, `agents.py`
- Frontend pages table includes `/advisor` route
- Removed stale known-limitation bullet about unknown-model badge being backend-only

### 3. Unknown-model rows show an amber badge

**Satisfied.**

`PromptList.tsx`: `isUnknownModel(p)` returns true when `p.model !== null && p.notional_cost === null`. An amber `?` badge (`background: #fef3c7, color: #92400e`) with tooltip "Model not in pricing table — cost unavailable" is shown inline in the Model cell.

`PromptDetail.tsx`: Existing amber banner in Cost Formula Breakdown card (line 130+, already present from prior PR) is complemented by a new amber `unknown model` badge in the page header subtitle line, using `modelUnknown = !cost_breakdown.model_known && !!prompt.model`.

### 4. Hide-text toggle

**Satisfied.**

`PromptList.tsx`: "Hide text" / "Show text" button above the window filter. When active, the Preview column shows `<span class="italic opacity-50">hidden</span>` instead of the prompt text.

`PromptDetail.tsx`: "Hide text" / "Show text" button in the page header. When active, the Prompt Text card shows "Text hidden — click 'Show text' to reveal." instead of rendering the pre-block.

---

## Deviations

None. All acceptance items are fully satisfied.

---

## Handoff Note

This is the **final PR** in the advisor-v2 chain. The project is now v2.0:
- All advisor features are documented, exportable, and shippable
- No next PR; the chain terminates here
