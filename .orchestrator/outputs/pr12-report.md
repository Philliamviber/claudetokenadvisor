# PR12 Audit Report — Budget Rules + Per-Scope Soft Caps (C11, CTA-017)

## Summary

Implements the `budget_rules` table with four scope types (session, repo_daily,
repo_weekly, automation_run), per-scope soft caps, advisory recommendation emission
when caps are crossed, and full CRUD API. All stop-condition text explicitly states
the app advises only and cannot enforce a live stop. Feed dedup ensures exactly one
active item per rule crossing.

---

## Files Changed

| File | Action | Purpose |
|---|---|---|
| `backend/budgets.py` | Created | Pure-function budget module: `compute_budget_status`, `rule_budget_cap`, `get_current_spend`, `evaluate_budget_rules`, `_stop_condition_text` |
| `backend/db.py` | Modified | Added `budget_rules` table to DDL; added `datetime` import; added CRUD helpers: `create_budget_rule`, `get_budget_rule`, `list_budget_rules`, `update_budget_rule`, `delete_budget_rule` |
| `backend/api.py` | Modified | Added Pydantic models `BudgetRuleCreate`/`BudgetRuleUpdate`; added 6 routes: GET/POST `/budget-rules`, GET/PUT/DELETE `/budget-rules/{rule_id}`, GET `/budget-rules/status` |
| `backend/advisor.py` | Modified | Fixed pre-existing `get_feed()` CTE bug: `r.created_at` → `created_at` (the `r` alias was not in scope inside the CTE body) |
| `backend/tests/test_budgets.py` | Created | 47 unit + integration tests covering all acceptance items |

---

## Commit

`cbc5637`
`feat(pr12): budget_rules table + per-scope soft caps (C11, CTA-017)`

---

## Acceptance Items

### 1. Rules user-editable; status computes against current spend

Full CRUD via REST API:
- `POST /budget-rules` — create with `{scope_type, scope_value, cap_dollars, label, enabled}`
- `GET /budget-rules` — list all rules
- `GET /budget-rules/{id}` — get one
- `PUT /budget-rules/{id}` — update any editable field
- `DELETE /budget-rules/{id}` — delete

`GET /budget-rules/status` evaluates all enabled rules against live DB spend:
- `session` → total notional cost for session_id
- `repo_daily` → last 24h cost filtered by repo_name
- `repo_weekly` → last 7d cost filtered by repo_name
- `automation_run` → last 5h cost (approximates one Claude Code rate-limit window)

`compute_budget_status()` in `budgets.py` returns `{current_spend, cap_dollars, remaining, pct_used, over_budget}`. Tests pin each threshold band in `TestComputeBudgetStatus`.

### 2. Exactly one deduped feed item per crossing

`rule_budget_cap()` uses type `budget_cap_{rule_id}` — unique per rule. The existing `get_feed()` CTE dedupes by `(session_id, type)` within the window, keeping only `MAX(id)`. Verified by `TestDedupExactlyOneFeedItem`:
- `test_crossing_same_rule_twice_produces_one_active_item`: evaluating same over-budget rule twice creates 2 recommendation rows, but `get_feed()` returns exactly 1 active item for that rule.
- `test_distinct_rules_each_get_one_feed_item`: two different over-budget rules each get their own feed slot.

### 3. UI/text states app advises but cannot enforce a live stop

Every `suggested_action` from `_stop_condition_text()` contains:
- "Note: ClaudeTokenAdvisor advises only — it cannot stop a live Claude Code run."
- CLAUDE.md stop-condition example text the user can wire in manually.

Tested in `TestStopConditionText` (6 tests) and `TestRuleBudgetCap::test_suggested_action_mentions_advises_only`.

The API response for `GET /budget-rules/status` includes:
```json
"note": "Notional spend values are estimates. ClaudeTokenAdvisor advises only — it cannot enforce a stop on a live Claude Code run."
```

---

## Test Results

```
47 passed in 0.09s  (test_budgets.py — PR12 tests)
424 passed, 1 failed total (full suite)
```

The 1 remaining failure is the pre-existing `test_timestamp_append.py::TestPartialLineAppend::test_complete_then_partial_only_complete_captured` — unrelated to PR12 and present before this PR.

### Bonus: Pre-existing failures fixed

The `get_feed()` CTE bug (`r.created_at` in a CTE body where `r` is not an alias)
was causing 3 pre-existing `test_feed.py` failures:
- `TestFeedTimeWindow::test_old_items_excluded_by_window`
- `TestFeedTimeWindow::test_recent_items_included`
- `TestFeedFields::test_empty_feed_when_no_recs`

Fixed by changing `"AND r.created_at >= ?"` → `"AND created_at >= ?"` in the time_filter variable. Net: 3 fewer failures, enabling the PR12 dedup acceptance tests.

**Before PR12:** 374 passed, 4 failed
**After PR12:**  424 passed, 1 failed

---

## Schema Details

```sql
CREATE TABLE IF NOT EXISTS budget_rules (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_type  TEXT NOT NULL,   -- 'session' | 'repo_daily' | 'repo_weekly' | 'automation_run'
    scope_value TEXT,            -- repo name or session_id; NULL means all
    cap_dollars REAL NOT NULL,
    label       TEXT,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_budget_scope ON budget_rules(scope_type, scope_value);
```

Migration: `CREATE TABLE IF NOT EXISTS` in DDL handles both fresh and existing DBs.

---

## Deviations

1. **Scope type naming:** orchestration plan lists `session/repo-daily/repo-weekly/automation-run` (hyphens); implemented as `session/repo_daily/repo_weekly/automation_run` (underscores) — Python/SQL convention, consistent with the main plan's `scope_type(repo/branch/agent/automation/global)` style.

2. **Pre-existing bug fix included:** `get_feed()` CTE alias bug fixed in `advisor.py`. This was blocking the dedup acceptance test and is a minimal correct fix.

3. **`automation_run` approximation:** without explicit run tracking, this scope type uses a 5h window (same as Claude Code's rate-limit window) as a proxy for "current run". Documented in code and report.

---

## What PR13 Must Know

- `budget_rules` table exists and is populated via CRUD API.
- `evaluate_budget_rules(conn)` evaluates all enabled rules against current spend and can emit recommendations — PR13 can add budget warnings for over-budget repos/branches by inserting rules or by calling this function.
- `get_current_spend(conn, "repo_daily", repo_name)` and `get_current_spend(conn, "repo_weekly", repo_name)` are the building blocks for cost-by-repo views.
- `get_feed()` CTE bug is now fixed — time-window filtering works correctly.
- Pre-existing test failure count: 1 (test_timestamp_append.py).
