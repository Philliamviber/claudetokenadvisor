STATUS: GREEN
Branch: advisor-v2
SHA: 4e68fc1
Tests: 94 passed (23 new in test_subagent.py, 71 prior — zero regressions)
Acceptance: cross-session fixture attributes subagent tokens to parent prompt; parent total = direct + subagent rollup; has_subagents/subagent_fanout columns live
Handoff for PR5: extract_parent_session_id() in backend.sessions is the linkage utility; prompts schema has has_subagents + subagent_fanout; incremental_rebuild sessions count now = parent sessions rebuilt; PR5 gate is PR2 green (independent of PR4)
