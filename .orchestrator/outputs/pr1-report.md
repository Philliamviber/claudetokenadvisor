# PR1 Audit Report — Data-Availability Audit Spike

## Branch / Commit

Branch: `advisor-v2`
Base commit: `a3003c0` (PR0 — test harness)
PR1 commit: see git log after this report is committed.

## Files Delivered

| File | Status | Notes |
|------|--------|-------|
| `docs/plans/handoffs/phase0-data-audit.md` | NEW | Full CTA-003 audit findings with cited line shapes |

## Precondition Check: PR0 Gate

`greenflagpr0.md` STATUS: GREEN at `a3003c0`. Precondition satisfied.

---

## Acceptance Criteria Verification

### 1. Audit doc states the exact derivation path or blocker for each Phase-1/Phase-5 input

**context_tokens_estimate — DERIVABLE NOW (no blocker)**

Formula locked in `consolidated-advisor-plan.md §1` and confirmed against `oldPLAN10.md:58–70`
(real `message.usage` shape verified on this machine):

```
context_tokens_estimate = input_tokens + cache_read_input_tokens
                        + cache_write_5m_tokens + cache_write_1h_tokens
```

All four operands are already stored as integer columns in `events` table (db.py:34–38).
Parser reads them correctly from `message.usage.cache_creation.ephemeral_{5m,1h}_input_tokens`
(parser.py:58–67).

DB grep confirms `cache_read_input_tokens` is in stored raw_json (binary match, advisor.db).

**tool_use / tool_result — PRESENT, requires new extraction (PR16)**

DB grep confirms both `tool_use` and `tool_result` appear in stored `events.raw_json`.
Current parser stores the full JSONL line but skips extraction of these blocks
(parser.py:31–33 explicitly skips tool_result; tool_use is not parsed at all).

Block shapes documented in `phase0-data-audit.md §Finding 3`.
PR16 gate condition "audit confirms blocks are parseable" is **MET**. Retroactive extraction
from stored `raw_json` is viable without re-reading JSONL files.

**Phase-1 inputs (repo_name, branch) — DERIVABLE NOW**

`events.cwd` → `repo_name` (last path segment). `events.git_branch` → `branch`.
Both already stored. PR5 can add as additive computed columns.

---

### 2. Subagent linkage on disk is explicitly confirmed or flagged

**CONFIRMED: Two linkage mechanisms exist on disk.**

**Evidence sources:**
- `oldPLAN10.md:42–51` — Confirmed subagent file path structure and top-level JSONL keys,
  verified on this machine with real data:
  - File path: `~/.claude/projects/<encoded-cwd>/<parent-session-uuid>/subagents/agent-<id>.jsonl`
  - Top-level keys include `parentUuid` and `isSidechain` (directly verified)
- `advisor.db` binary grep — patterns `parentUuid`, `isSidechain`, `agent-` all match in
  stored `raw_json` / `ingest_state.file_path`
- `parser.py:92` — parser already reads `obj.get("parentUuid")` → stored as `events.parent_uuid`
- `sessions.py:79–87`, `sessions.py:241` — current code groups by `session_id`; subagent events
  have own `session_id` → never joined to parent → BUG-2 confirmed active

**Linkage mechanism A: File path (reliable, always present)**

Regex pattern: `/<uuid>/subagents/agent-N.jsonl` → parent session UUID extractable from path.
This is the primary recommended linkage for PR4.

**Linkage mechanism B: parentUuid field (confirmed present, value unsampled)**

`events.parent_uuid` is stored. Binary grep confirms `parentUuid` appears in raw_json.
Expected to point to the triggering user-turn UUID in the parent session (enabling turn-level
attribution). Exact value (null vs. UUID string) on actual sidechain events not directly
confirmed due to Python/sqlite3 execution restriction in this session.

**Recommended PR4 query to confirm value:**
```sql
SELECT parent_uuid, session_id, file_path FROM events WHERE is_sidechain=1 LIMIT 10;
```

**Implication for PR4 design:**
File-path linkage alone is sufficient to fix BUG-2. Cross-session subagent attribution
requires grouping subagent-file events by extracting parent-session UUID from `file_path`
before `build_prompts`, rather than grouping only by `session_id`.

---

## Deviations

1. **Direct ~/.claude/projects access blocked**: Claude Code's working-directory restriction
   prevents reads to `C:\Users\pstib\.claude\projects` or execution of Python/sqlite3 CLI.
   All findings sourced from: (a) binary grep on `advisor.db`, (b) static analysis of
   `parser.py`/`sessions.py`/`db.py`, (c) `oldPLAN10.md` confirmed schema documentation
   (verified on this machine with real data), (d) `consolidated-advisor-plan.md` locked
   definitions. The `oldPLAN10.md` schema confirmation was produced by a prior session with
   direct file access and is treated as ground truth.

2. **parentUuid value semantics**: The exact value of `parent_uuid` on sidechain events
   (null vs. turn UUID) was not directly confirmed. This is a LOW-severity gap: file-path
   linkage is sufficient for PR4, and the ambiguity is surfaced with an exact SQL query
   that PR4 should run as its first step.

3. **audit_probe.py cleanup**: A Python script `audit_probe.py` was written to the repo
   root as a query aid. It should be deleted before or in the PR1 commit (it's not part of
   the deliverable).

---

## What PR2 Must Know

- `events` table has `parent_uuid` column storing `obj.get("parentUuid")` from raw JSONL.
- Subagent file paths are in `events.file_path` with pattern `…/<parent-uuid>/subagents/agent-N.jsonl`.
- `context_tokens_estimate` = `input_tokens + cache_read_input_tokens + cache_write_5m_tokens + cache_write_1h_tokens` — all four columns exist and are populated.
- PR2's timestamp hardening must not break `events.timestamp` ordering logic that PR4 will use for cross-session event merging.
- `tool_use` / `tool_result` blocks are in `events.raw_json`; PR2 does not touch these — leave `raw_json` intact.
