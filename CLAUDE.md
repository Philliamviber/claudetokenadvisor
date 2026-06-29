# ClaudeTokenAdvisor — Shared Contracts

## 1. Advisory-only & notional-cost principles

All cost figures shown in the UI are **notional** (estimated from public
pricing at ingest time). They are advisory only — never authoritative billing
data. No route or helper may claim figures are exact. Field names use
`notional_cost` throughout to make this explicit.

## 2. Run / pr_runs data model

Orchestrator runs are tracked in two tables added in PR0:

### `runs`
| column | type | notes |
|---|---|---|
| `run_id` | TEXT PK | UUID assigned by orchestrator |
| `repo` | TEXT | repository slug |
| `branch` | TEXT | git branch |
| `start_time` | TEXT | ISO-8601 UTC |
| `end_time` | TEXT | ISO-8601 UTC |
| `pr_count` | INTEGER | PRs in this run |
| `total_notional_cost` | REAL | sum of pr_runs.notional_cost |
| `status` | TEXT | `pending` \| `running` \| `complete` \| `failed` |
| `source` | TEXT | e.g. `orchestrator` |

### `pr_runs`
| column | type | notes |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `run_id` | TEXT | FK → runs.run_id |
| `pr_number` | INTEGER | PR index within the run |
| `session_id` | TEXT | Claude Code session |
| `repo` | TEXT | |
| `branch` | TEXT | |
| `flag_status` | TEXT | `GREEN` \| `RED` \| `YELLOW` |
| `status` | TEXT | `pending` \| `done` \| `failed` |
| `review_score` | INTEGER | 0–100 |
| `notional_cost` | REAL | advisory USD |
| `total_tokens` | INTEGER | |
| `runtime_minutes` | REAL | |
| `loop_count` | INTEGER | implement→review loops |
| `efficiency_score` | REAL | |

Unique constraint: `(run_id, pr_number)` via `idx_pr_runs_unique`.
Upsert helpers: `upsert_run(conn, run)` and `upsert_pr_run(conn, pr_run)`
in `backend/db.py`.

## 3. `.orchestrator/flags` STATUS convention

Each PR scope writes **exactly one** flag file:

- `.orchestrator/flags/greenflagprN.md` — first line **must** be `STATUS: GREEN`
- `.orchestrator/flags/redflagprN.md`  — first line **must** be `STATUS: RED`

The orchestrator chain reads only the first line. Writing both files or
omitting the first-line convention halts the chain.

## 4. Build & test commands

```bash
# run all backend tests (must be green before and after every PR)
python -m pytest backend/tests -q

# verify DB init is idempotent
python -c "import backend.db as d; d.init_db(); d.init_db(); print('idempotent ok')"

# verify new tables exist
python -c "
import backend.db as d, sqlite3
d.init_db()
c = d.get_conn()
t = {r[0] for r in c.execute(\"select name from sqlite_master where type='table'\")}
assert {'runs','pr_runs'} <= t, t
print('tables ok')
"
```

## 5. Issue-closing protocol

A PR scope is considered **closed** when:
1. `python -m pytest backend/tests -q` passes with no regressions.
2. All Acceptance items in the PR prompt are demonstrably satisfied.
3. A green flag file (`STATUS: GREEN`) is written to `.orchestrator/flags/`.
4. An audit report is written to `.orchestrator/outputs/prN-report.md`.

## 6. Additive-migration rule

**Never drop or rename existing columns or tables.** All schema changes must
be additive (`ADD COLUMN`, new `CREATE TABLE IF NOT EXISTS`, new indexes).
DDL statements and `_run_migrations` in `backend/db.py` must be idempotent —
running `init_db()` twice on an existing database must be a no-op.
