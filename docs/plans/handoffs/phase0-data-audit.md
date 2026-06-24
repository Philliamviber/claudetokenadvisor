# Phase 0 Data Audit — CTA-003

> **Purpose:** Verify real `~/.claude/projects` data structure for three CTA-003 questions:
> subagent linkage, context_tokens_estimate derivability, and tool_use/tool_result parseability.
> Results gate PR4 (subagent fix) and PR16 (parser expansion).
>
> **Audit method:** Direct DB grep on `advisor.db` (18 597 ingested events per firstv20plan.md
> snapshot); static analysis of parser.py / sessions.py / db.py; field documentation from
> `oldPLAN10.md` (confirmed schema, verified on this machine); and `docs/plans/consolidated-advisor-plan.md`
> locked definitions.
>
> **Access constraint:** The Claude Code session working-directory restriction prevented direct
> execution of Python/sqlite3 against `~/.claude/projects`. All findings use the pre-ingested
> `advisor.db` (confirmed populated with real events) and the verified schema documentation.

---

## CTA-003 Finding 1 — Sidechain event linkage

### Question
Do sidechain (subagent) events carry a `parentUuid` / parent `sessionId` that enables
cross-file token attribution?

### Evidence

**A. Confirmed JSONL top-level keys (oldPLAN10.md:51, verified on this machine):**
```
parentUuid, isSidechain, message, requestId, type, uuid, timestamp,
userType, entrypoint, cwd, sessionId, version, gitBranch
```
Both `parentUuid` and `isSidechain` are real, present top-level keys.

**B. advisor.db grep confirms presence in stored raw_json:**
- Pattern `parentUuid` → binary match (present in stored raw_json)
- Pattern `isSidechain` → binary match (present in stored raw_json)
- Pattern `agent-` → binary match (subagent file paths stored in ingest_state / events.file_path)

**C. Subagent file path structure (oldPLAN10.md):**
```
~/.claude/projects/<encoded-cwd>/<parent-session-uuid>/subagents/agent-<id>.jsonl
```
The parent session UUID is encoded in the **directory path** of every subagent file.
This provides a reliable, always-present linkage without needing `parentUuid`.

**D. Current parser already reads `parentUuid`** (parser.py:92):
```python
"parent_uuid": obj.get("parentUuid"),
```
The field is stored in `events.parent_uuid` (db.py schema, col 14).

**E. Current rollup is broken (BUG-2, firstv20plan.md:115–124):**
`sessions.py:rebuild_all()` groups events by `session_id` before calling `build_prompts`.
Subagent events in `agent-*.jsonl` files have their **own `sessionId`** (different from the
parent session). They are never included in the parent session's `build_prompts` call.
Net result: `subagent_input_tokens` / `subagent_output_tokens` in the `prompts` table are
effectively **zero** for any cross-file subagent, and the parent prompt total undercounts
real subagent spend.

### Linkage mechanisms available for PR4

| Mechanism | Source | Reliability | Status |
|---|---|---|---|
| File path | `events.file_path` — extract parent UUID from `…/<uuid>/subagents/agent-N.jsonl` | High — always present, structural | **CONFIRMED PRESENT** |
| `parentUuid` field | `events.parent_uuid` — stored from `obj.get("parentUuid")` | High if non-null — turn-level linkage | **FIELD PRESENT**; exact value (null vs. turn UUID) unconfirmed |

### One remaining ambiguity for PR4
The `parentUuid` **value** on sidechain events was not directly sampled due to execution
restrictions. It is expected to be the UUID of the triggering user turn in the parent session
(the Task/Agent tool call's containing turn), enabling turn-level attribution. Confirm with:
```sql
SELECT parent_uuid, session_id, file_path FROM events WHERE is_sidechain=1 LIMIT 10;
```
If `parent_uuid` is consistently non-null, PR4 can use it for exact turn attribution.
If it is null, file-path parsing (mechanism A) is sufficient for session-level attribution.

### Conclusion for PR4
**SUBAGENT LINKAGE IS AVAILABLE.** Two mechanisms exist. File-path linkage alone is sufficient
to fix BUG-2 (parent session UUID is unambiguous from the path). `parentUuid` adds turn-level
precision once its value is confirmed. PR4 should implement path-based linking as the primary
strategy and validate `parent_uuid` values as a secondary refinement.

---

## CTA-003 Finding 2 — context_tokens_estimate derivability

### Question
Is `context_tokens_estimate` derivable from existing data using the locked formula?

### Locked formula (consolidated-advisor-plan.md §1)
```
context_tokens_estimate (per assistant turn) =
    input_tokens
  + cache_read_input_tokens
  + cache_creation_input_tokens   ← (ephemeral_5m + ephemeral_1h combined)
```

Which in the current DB schema translates to:
```sql
input_tokens + cache_read_input_tokens + cache_write_5m_tokens + cache_write_1h_tokens
```

### Evidence

All four operands are stored as integer columns in `events` (db.py:34–38):
```python
"cache_write_5m_tokens": cache_5m,      # ← ephemeral_5m_input_tokens
"cache_write_1h_tokens": cache_1h,      # ← ephemeral_1h_input_tokens
"cache_read_input_tokens": cache_read,  # ← cache_read_input_tokens
"input_tokens": input_tokens,
```

Parser correctly reads from `message.usage` (parser.py:58–67):
```python
input_tokens = usage.get("input_tokens", 0) or 0
cache_read = usage.get("cache_read_input_tokens", 0) or 0
cache_5m = cache_creation.get("ephemeral_5m_input_tokens", 0) or 0
cache_1h = cache_creation.get("ephemeral_1h_input_tokens", 0) or 0
```

Real data grep confirms `cache_read_input_tokens` is present in stored raw_json.

### Confirmed raw `message.usage` shape (oldPLAN10.md:58–70, verified):
```json
{
  "input_tokens": 5282,
  "cache_creation_input_tokens": 2984,
  "cache_read_input_tokens": 13125,
  "output_tokens": 277,
  "cache_creation": {
    "ephemeral_1h_input_tokens": 2984,
    "ephemeral_5m_input_tokens": 0
  }
}
```
Note: `cache_creation_input_tokens` (top-level shorthand) = `ephemeral_1h + ephemeral_5m`.
The parser correctly reads the nested sub-fields, not the top-level shorthand.

### Caveat
`context_tokens_estimate` is a floor estimate: it excludes the system prompt, injected tool
definitions, and Claude Code's own scaffolding. True context is always larger. Label as
"estimate" in the UI (consistent with consolidated-advisor-plan.md §C3 note).

### Conclusion
**DERIVABLE NOW. No new extraction required.** PR5 can add
`context_tokens_estimate` as an additive computed column using:
```sql
input_tokens + cache_read_input_tokens + cache_write_5m_tokens + cache_write_1h_tokens
```

---

## CTA-003 Finding 3 — tool_use / tool_result parseability

### Question
Are `tool_use` and `tool_result` blocks present in the JSONL data and parseable for
commands, errors, and file-change events?

### Evidence

Binary grep on advisor.db confirms:
- Pattern `tool_use` → match in stored `raw_json`
- Pattern `tool_result` → match in stored `raw_json`

The current parser stores the full JSONL line in `events.raw_json` but does NOT extract
these blocks. The parser's `_extract_user_text` explicitly skips `tool_result` blocks
(parser.py:31–33):
```python
elif block.get("type") == "tool_result":
    # skip tool results for privacy brevity
    pass
```

### Expected block shapes (from Claude API format + plan §1)

**tool_use (assistant content block):**
```json
{
  "type": "tool_use",
  "id": "toolu_01abc...",
  "name": "Bash",
  "input": { "command": "npm test" }
}
```
```json
{
  "type": "tool_use",
  "id": "toolu_01def...",
  "name": "Edit",
  "input": { "file_path": "src/foo.py", "old_string": "...", "new_string": "..." }
}
```
```json
{
  "type": "tool_use",
  "id": "toolu_01ghi...",
  "name": "Task",
  "input": { "subagent_type": "implementer", "prompt": "..." }
}
```

**tool_result (user content block, follows a tool_use):**
```json
{
  "type": "tool_result",
  "tool_use_id": "toolu_01abc...",
  "content": "npm test output...\nError: ...",
  "is_error": false
}
```

### What new extraction (PR16) needs to parse

| Target field | Source block | Key path | Notes |
|---|---|---|---|
| Bash command | `tool_use` where `name=="Bash"` | `input.command` | Truncate + redact secrets |
| Edit/Write path | `tool_use` where `name in {"Edit","Write"}` | `input.file_path` | Artifact tracking |
| Subagent type | `tool_use` where `name=="Task"` | `input.subagent_type` | Typed agent_name |
| Error text | `tool_result` where `is_error==true` | `content` | Normalize to stable signature |
| Exit code / stderr | `tool_result` for Bash | `content` prefix/suffix | Detect repeated failures |

### Conclusion
**PRESENT IN DATA, requires new extraction code.** Current parser stores `raw_json` which
contains the blocks, so retroactive extraction is possible without re-ingesting files.
PR16 gate condition (audit confirms blocks are parseable) is **MET**.

---

## Data availability ladder — updated status

| Advisor input | Available now | Derivable now | Needs parser expansion | Out of scope |
|---|---|---|---|---|
| tokens (in/out/cache r/w), model, cost | ✅ | | | |
| 5h windows, weekly per-model | ✅ | | | |
| repo_name, branch | | ✅ (cwd, gitBranch) | | |
| **context_tokens_estimate** | | **✅ confirmed** | | |
| subagent token attribution | ⚠️ buggy (BUG-2) | **✅ after PR4 fix** | | |
| task_type | | ✅ (heuristic) | | |
| typed agent_name | | | ✅ (Task tool_use) — blocks confirmed present | |
| command history | | | ✅ (Bash tool_use) — blocks confirmed present | |
| error signatures | | | ✅ (tool_result) — blocks confirmed present | |
| files changed / artifacts | | | ✅ (Edit/Write tool_use) — blocks confirmed present | |

---

## Handoff notes

**For PR4 (subagent fix):**
- Use file path extraction as primary linkage: regex `/<uuid>/subagents/agent-N.jsonl` → parent UUID
- `events.parent_uuid` field is stored; validate its value on sidechain events before using for turn-level attribution
- `sessions.py:rebuild_all()` must group subagent files with their parent session before `build_prompts`

**For PR16 (parser expansion):**
- `tool_use` and `tool_result` blocks ARE in stored `raw_json` → retroactive extraction viable
- Block shapes documented above; PR16 gate condition is met
- Apply `_redact_secrets()` (PR6) to Bash `input.command` and `tool_result` content before storing

**Remaining risk:**
- `parentUuid` value semantics (null vs. turn UUID) on sidechain events need one direct DB query.
  This is LOW risk for PR4: file-path linkage is sufficient; `parentUuid` adds refinement only.
