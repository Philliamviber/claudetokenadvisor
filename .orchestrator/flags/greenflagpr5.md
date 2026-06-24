STATUS: GREEN
Branch: advisor-v2 @ 5c38212a8180362e687d2200bca2cea6116aed5d
Migration: additive ALTER TABLE on events; idempotent; backup at advisor.db.pr5.bak.
Tests: 25/25 PR5 tests pass; 118/119 full suite (1 pre-existing failure unrelated to PR5).
PR6 note: context_tokens_estimate series (per session_id, ordered by timestamp) is ready for the Context Bloat Tracker (C3); existing DB rows have NULL — backfill from stored cwd/token columns if needed.
