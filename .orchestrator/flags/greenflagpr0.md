STATUS: GREEN
Branch: advisor-v2
SHA: b847d9f15886910c63dff2879996cba77420cc83
PR1 handoff: `runs` and `pr_runs` tables live in DB; `upsert_run`/`upsert_pr_run` in `backend/db.py`; CLAUDE.md at repo root; 673 tests green; unique index on (run_id, pr_number) created via `_run_migrations` — call `init_db()` before using upserts.
