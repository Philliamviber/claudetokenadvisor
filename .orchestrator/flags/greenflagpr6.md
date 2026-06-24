STATUS: GREEN
Branch: advisor-v2 @ 5ef8458ba95e17d0d0435492f4ef0b4a5acc7645
PR6 complete: redact_secrets() in backend/redact.py covers sk-ant- + ghp_; applied at ingest (user_text) and reviewer send path; raw_json set to NULL at parse time; POST /admin/purge-raw-json wipes existing blobs; 11 tests all pass (129/130 suite — 1 pre-existing failure unrelated to PR6).
PR7 handoff: redact_secrets() is importable from backend.redact; raw_json column exists but is always NULL for new events; PR16 extends redaction to commands/errors.
