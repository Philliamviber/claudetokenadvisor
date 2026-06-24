STATUS: GREEN
Branch: advisor-v2
SHA: a19e1c1
Files: backend/sessions.py (incremental_rebuild), backend/api.py (_INGEST_LOCK + route guards), backend/tests/test_incremental.py (10 tests)
Acceptance 1 (reconciliation): 5 tests in TestReconciliation cover single/multi-session full-vs-incremental equivalence, touched-only guarantee, no-op on empty, and window assignment consistency.
Acceptance 2 (409 lock): 5 tests in TestIngestLock cover lock existence, non-reentrance, 409 on held lock (both ingest routes), release on success, release on exception, concurrent thread gets 409.
PR4 note: incremental_rebuild is now the normal ingest path; rebuild_all is admin-only; _INGEST_LOCK is importable from backend.api for tests.
