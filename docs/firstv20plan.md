# ClaudeTokenAdvisor — v2.0 Revamp Sprint Plan

**Status:** Planning only. No code changes made by this document.
**Author:** Architecture review (Opus), 2026-06-23.
**Audience:** the implementing engineer / a parallel Sonnet build session.
**Scope of this doc:** architecture, user-token security, risks, sequencing, test
strategy, and a code-review checklist for a single major-revamp release (v2.0).

> **Why "v2.0" and not a feature drip:** the current code (v0.1.0) is a working
> vertical slice but carries a small number of *correctness* and *data-security*
> defects that affect every number the app shows and every byte it stores. A
> revamp that hardens these foundations first — then layers the deferred features
> from `whatcomesnext.md` on top — is lower-risk than shipping features onto an
> unverified parser/cost/window core.

---

## 0. Reviewer's snapshot of the repo (as reviewed)

| Area | State |
|---|---|
| Backend | FastAPI, sync routes, 10 modules under `backend/` |
| Frontend | React 19 + Vite + Recharts + Tailwind, 6 pages |
| Storage | single SQLite file `advisor.db` (WAL), ~117 MB, 18,597 events |
| Tests | **none** (no `tests/` dir, no CI) |
| Pricing | `pricing.json` (4 models) |
| GitHub issues | **0 open, 0 closed** — there is no issue backlog online |
| De-facto backlog | `whatcomesnext.md` (12 items) + `PLAN.md` |
| Git | clean working tree on a single remote `origin` (`Philliamviber/claudetokenadvisor`) |

### Note on "review all GitHub issues"

`gh issue list --state all` returns an empty set: the online repo has **no issues
filed at all**. This plan therefore treats `whatcomesnext.md` as the authoritative
backlog (it is an explicit, prioritized roadmap the prior session left behind) and
folds it into the sprint. If issues are filed later, map them to the workstreams in
§4 by label.

---

## 1. Current architecture (as-built)

```
Claude Code JSONL transcripts (~/.claude/projects/**/*.jsonl, incl. agent-*.jsonl)
        │  parser.py  (append-aware: tracks byte offset + mtime in ingest_state)
        ▼
   events table  ── raw_json (full line), user_text (≤10k chars), token counts, notional_cost
        │  sessions.py  rebuild_all()  (FULL recompute every run)
        ├──► prompts   (user turn + following assistant turns; subagent rollup)
        ├──► sessions  (per sessionId)
        └──► windows   (5-hour gap/duration-bounded buckets)
        │
   api.py (FastAPI)  ── /windows /sessions /prompts /stats /usage/current /settings /export.csv /ingest
        │                /prompts/{id}/review → reviewer.py → Anthropic API (on-demand only)
        ▼
   frontend (axios → http://localhost:8000, hardcoded)
```

**Data-flow facts that matter for the revamp**
- Ingest runs on FastAPI startup (`lifespan`) **and** on `POST /ingest`; both call
  `parse_all()` then `rebuild_all()`. There is no mutual-exclusion lock.
- `rebuild_all()` reads **every** event and rebuilds **all** prompts/sessions/windows
  on each invocation — O(total history), not incremental. ([backend/sessions.py:216](backend/sessions.py#L216))
- `prompts` are grouped **per `session_id`** ([backend/sessions.py:241](backend/sessions.py#L241)),
  but subagent turns may live in a **separate** `agent-*.jsonl` with their **own**
  `sessionId`. The `is_sidechain` rollup in `build_prompts` only sees events in the
  same session list — so cross-file subagent attribution is suspect (see §3, BUG-2).
- The API has **no authentication** and `PUT /settings` can rewrite
  `claude_data_dir` to an arbitrary path, which the parser then walks and copies
  into the DB (see §3, SEC-2).

---

## 2. Goals & non-goals for v2.0

**Goals**
1. **Trustworthy numbers.** Lock the parser, cost formula, and window algorithm
   behind tests before any feature work. A token tracker that is silently wrong is
   worse than no tracker.
2. **User-token / secret security.** Treat the transcript corpus and the Anthropic
   API key as sensitive material. Minimize what is stored, redact what is stored,
   and never persist the API key in plaintext. (Dedicated section §6.)
3. **Incremental, restart-safe ingest.** No full O(history) rebuild on every poll;
   no double-run race.
4. **Single configurable origin** (Vite proxy) and **persistent settings**.
5. **Ship the high-value deferred items** from `whatcomesnext.md` that ride on the
   hardened core (unknown-model badge, hide-text toggle, ingest progress, license).

**Non-goals for v2.0 (explicitly deferred to v2.1+)**
- Batch AI review via the Anthropic Batch API (`whatcomesnext.md` #12).
- Multi-user / hosted deployment, auth providers, accounts.
- Switching the reviewer to native structured output (#8) — *nice-to-have, can land
  if time allows; not a release blocker.*
- Screenshots in README (#10) — docs polish, post-release.

---

## 3. Findings: bugs & risks (the core of the release)

Each item is tagged **BUG** (correctness) or **SEC** (security), with a severity and
a feasibility note. Severity = user-visible-impact × likelihood. "Feasible with
release" means it is self-contained, testable, and does not require an architecture
the sprint isn't already building.

### Correctness

**BUG-1 — `rebuild_all()` is a full recompute on every ingest. (Sev: High — perf/scaling)**
`POST /ingest` (called by the UI "Refresh") and startup both re-read all 18k+ events
and rebuild all derived tables. As history grows this becomes the dominant latency
and blocks the event loop (sync route in threadpool, but holds a write transaction).
*Fix:* make rebuild incremental (recompute only sessions/windows touched by newly
ingested events) OR debounce + run off the request path. Feasible; see §4 WS-B.
Ref: [backend/sessions.py:216](backend/sessions.py#L216), [backend/api.py:516](backend/api.py#L516).

**BUG-2 — Subagent token rollup likely zero across separate transcript files. (Sev: High — wrong numbers)**
`build_prompts` rolls up `is_sidechain` events, but prompts are grouped per
`session_id` and subagent turns can be written to a different file/session. Net
effect: `subagent_input_tokens`/`subagent_output_tokens` and the parent prompt's
totals may **undercount** real subagent spend — a headline metric for this app.
*Action:* first **verify** against real data (assert whether sidechain events share
the parent `sessionId` or carry a `parentUuid`/parent session link), then correct
the grouping to stitch subagent sessions into their parent prompt. This is the
single most important correctness item to confirm before release.
Ref: [backend/sessions.py:79](backend/sessions.py#L79), [backend/sessions.py:241](backend/sessions.py#L241).

**BUG-3 — `upsert_event` ON CONFLICT updates only `model`+`notional_cost`. (Sev: Med)**
If an event is ever re-parsed (offset reset, file rewrite, schema change), token
counts and `user_text` will not be corrected. Combined with the offset-only
append logic, a corrected upstream line is silently ignored.
*Fix:* either make the upsert update all derived columns, or document the
append-only contract and add a "force reparse" path that clears `ingest_state`.
Ref: [backend/db.py:162](backend/db.py#L162).

**BUG-4 — Append parser can read a partially-written final line. (Sev: Med — live files)**
Claude Code appends to JSONL while the app ingests. `parse_file` seeks to
`last_offset` and reads to EOF, recording `new_offset = f.tell()` even if the last
line was a half-written record (no trailing newline). `_parse_line` will drop the
malformed half-line (good), but the offset advances past it, so the **completed**
line is never re-read → permanent loss of that event.
*Fix:* only advance `last_offset` to the start of the last line that ended in `\n`;
buffer/ignore a trailing partial line. Add a regression test.
Ref: [backend/parser.py:116](backend/parser.py#L116).

**BUG-5 — Timestamp ordering relies on lexical string sort. (Sev: Med)**
Prompts/windows/sessions are ordered by the raw timestamp **string**
(`sorted(..., key=lambda e: e["timestamp"])` and `ORDER BY timestamp`). This is
correct only if every timestamp is the same ISO-8601 shape (UTC `Z`, identical
fractional precision). Mixed `Z` vs `+00:00`, or varying millisecond digits, breaks
ordering and therefore window boundaries.
*Fix:* normalize timestamps to a canonical UTC ISO form (or epoch ms) at parse time;
sort/compare on that. Add a fixture with mixed formats.
Ref: [backend/sessions.py:61](backend/sessions.py#L61), [backend/parser.py:84](backend/parser.py#L84).

**BUG-6 — Concurrent ingest race (startup vs. `POST /ingest`, or two clients). (Sev: Med)**
No lock guards `parse_all`/`rebuild_all`. Two overlapping ingests can interleave
writes and produce transient wrong rollups or `database is locked` errors.
*Fix:* a process-level ingest lock (e.g. `asyncio.Lock` or a DB sentinel row) +
return `409`/"already running" if busy. Pairs naturally with the WS-C progress
endpoint. Ref: [backend/api.py:28](backend/api.py#L28), [backend/api.py:516](backend/api.py#L516).

**BUG-7 — `_sum_tokens` "dominant model" is just the last event seen. (Sev: Low)**
`model` is overwritten by each event with a model; the final value wins, not the
most-used/most-expensive. Mislabels a prompt's model when a turn switches models.
*Fix:* pick model by max output (or max cost) contribution. Low impact, cheap.
Ref: [backend/sessions.py:49](backend/sessions.py#L49).

**BUG-8 — Detail-view turn window vs. prompt grouping can disagree. (Sev: Low)**
`GET /prompts/{id}` recomputes the turn list by "assistant events between this user
ts and the next user ts" ([backend/api.py:161](backend/api.py#L161)), which is a
*different* rule than `build_prompts` (which keys on `is_sidechain` and session
membership). The detail turns can include/exclude rows the prompt rollup didn't.
*Fix:* derive turns from the same grouping that produced the prompt totals (store a
prompt↔event mapping, or reuse one function for both).

**BUG-9 — No pagination on `/prompts`, `/sessions`, `/stats` time series. (Sev: Low→Med at scale)**
These return the full table as one JSON array. At 18k events / thousands of prompts
this is already a multi-MB payload. *Fix:* add `limit`/`offset` (or keyset) params;
default a sane page size. Feasible, but coordinate the API contract change with the
frontend (see concurrency note §8).

### Security — user token & secret handling

**SEC-1 — The DB is a full, unredacted plaintext copy of every transcript. (Sev: HIGH)**
`events.raw_json` stores the **entire** JSONL line (avg ~5 KB × 18.6k ≈ ~96 MB of
raw text), including tool results, pasted file contents, and any secrets/PII the
user ever typed or pasted into Claude Code. `user_text` is only truncated (10k),
not redacted. `advisor.db` is gitignored (good) but unencrypted and world-readable
on disk. This is the central "user token security" exposure.
*Fixes (layered, all in scope):*
  - **Stop storing `raw_json` wholesale.** Persist only the fields the app actually
    queries; drop `raw_json` or store a minimal, redacted subset. Nothing in the
    current API reads `raw_json` except `SELECT *` — verify and remove the column,
    or gate it behind an explicit opt-in flag.
  - **Redaction at the boundary.** Add `_redact_secrets()` in `parser.py` (covers
    `sk-ant-…`, `ghp_…`, `Bearer …`, `password=…`, `api_key=…`, AWS keys, JWTs) and
    run it on any text before it is written. (`whatcomesnext.md` #9 — promote from
    "Later" to **release-blocking**.)
  - **Provide a "purge stored text" maintenance route** so a user can wipe
    `user_text`/`raw_json` without deleting their metrics.
Ref: [backend/parser.py:17](backend/parser.py#L17), [backend/db.py:42](backend/db.py#L42).

**SEC-2 — `PUT /settings` allows arbitrary local file read via `claude_data_dir`. (Sev: HIGH for a localhost daemon)**
There is no auth. `update()` accepts any `claude_data_dir`; the parser then walks
`{dir}/projects/**` and copies file contents into the DB, and `detect_tier()` reads
`{dir}/../.claude.json`. A malicious local page (or any process that can reach
`localhost:8000`) can repoint the data dir and exfiltrate arbitrary `*.jsonl` on the
machine into a queryable store.
*Fixes:*
  - Validate/allowlist `claude_data_dir` (must resolve under the user's home; reject
    traversal). Reject changing it to a path containing no `projects/`.
  - Add a lightweight local-only guard: bind uvicorn to `127.0.0.1` **and** require a
    same-origin/loopback check or a local token header on mutating routes.
  - Tighten CORS: `allow_methods=["*"]` + `allow_credentials=True` is broader than
    needed; restrict methods to those actually used and drop credentials (the app
    uses none). Ref: [backend/api.py:49](backend/api.py#L49), [backend/config.py:55](backend/config.py#L55).

**SEC-3 — API-key persistence must NOT land as plaintext in the DB. (Sev: HIGH — forward-looking)**
Today the Anthropic key lives only in process memory and is correctly never returned
by the API (`to_dict()` exposes `has_api_key` only — good, [backend/config.py:46](backend/config.py#L46)).
But `whatcomesnext.md` #3 asks to **persist settings to a SQLite `settings` table**.
If implemented naïvely, the key would be written in plaintext next to the transcript
corpus. **Hard rule for this release:** persist non-secret settings to the DB, but
keep the API key in env/OS keyring/`.env` only — never in `advisor.db`. Document the
split. This is the most important sequencing constraint between two backlog items.
Ref: [backend/config.py:64](backend/config.py#L64), `whatcomesnext.md` #3.

**SEC-4 — Prompt text (possibly containing secrets) is sent to the Anthropic API on review. (Sev: Med — inherent, needs consent + redaction)**
`run_review` sends up to 8000 chars of `user_text` to Anthropic. That is the
feature's purpose, but it should (a) run the **same** redaction as storage before
sending, and (b) show a one-time "this sends your prompt text to Anthropic" consent
note in the UI. Ref: [backend/reviewer.py:84](backend/reviewer.py#L84).

**SEC-5 — `POST /ingest` and review errors echo raw exception strings. (Sev: Low)**
`raise HTTPException(status_code=500, detail=str(e))` and review `Review failed: {e}`
can leak absolute filesystem paths into the UI. Fine for single-user localhost;
sanitize before any non-local use. Ref: [backend/api.py:527](backend/api.py#L527),
[backend/reviewer.py:221](backend/reviewer.py#L221).

### Lower-priority / hygiene
- **Caps are guesses.** `TIER_CAPS` numbers are explicitly "approximate"
  ([backend/limits.py:19](backend/limits.py#L19)); the UI shows % bars against them.
  Add a visible "estimated cap" disclaimer so users don't trust the % as exact.
- **`fmtCost`/notional money uses floats.** Acceptable (notional), but keep rounding
  centralized.
- **No `LICENSE`** ( `whatcomesnext.md` #7) — include in this release.
- **`DATABASE_PATH` advertised in `.env.example` but unread** — wire it up or remove
  the stanza to avoid a false promise. Ref: [.env.example:36](.env.example#L36).

---

## 4. Workstreams & sequencing

Work is grouped so the **foundation hardens before features land**, and so a parallel
agent can take a workstream with minimal file-level collision (see §8).

### Phase 0 — Safety net (do first, blocks everything)
- **WS-A: Test harness + fixtures.** Stand up `tests/` + pytest + a GitHub Actions CI
  job. Author the three suites already specified in `whatcomesnext.md` #2
  (`test_parser.py`, `test_pricing.py`, `test_sessions.py`) **plus** new regression
  tests for BUG-4 (partial line), BUG-5 (mixed timestamps), and SEC-1 redaction.
  *Rationale:* nothing else should be merged without these green.

### Phase 1 — Correctness core
- **WS-B: Parser & rebuild hardening.** BUG-3, BUG-4, BUG-5, BUG-1 (incremental
  rebuild), BUG-7. Touches `parser.py`, `sessions.py`, `db.py`.
- **WS-C: Ingest concurrency + progress.** BUG-6 (ingest lock) and the
  `GET /ingest/status` endpoint (`whatcomesnext.md` #5). Touches `api.py` + a small
  frontend poll in `Dashboard.tsx`.
- **WS-D: Subagent attribution.** BUG-2 — *spike first* (verify the real JSONL
  linkage on disk), then fix grouping. Highest-value number fix. Touches
  `sessions.py` (+ possibly `parser.py` to capture a parent link).

### Phase 2 — Security hardening
- **WS-E: Transcript-data minimization & redaction.** SEC-1 + SEC-4 redaction,
  purge route, drop/limit `raw_json`. Touches `parser.py`, `db.py`, a migration.
- **WS-F: Local-API hardening.** SEC-2 (`claude_data_dir` allowlist, loopback guard,
  CORS tightening) + SEC-5 error sanitization. Touches `api.py`, `config.py`.
- **WS-G: Settings persistence — secret-safe.** `whatcomesnext.md` #3, implemented
  under the SEC-3 rule (non-secrets → DB `settings` table; API key → env/keyring
  only). Touches `config.py`, `db.py`, `SettingsPage.tsx` copy.

### Phase 3 — Config & UX that ride on the hardened core
- **WS-H: Vite proxy / single origin.** `whatcomesnext.md` #1. `vite.config.ts` +
  `api.ts` `baseURL: '/api'`. Low-risk, do early to de-risk frontend/back coupling.
- **WS-I: Frontend signal surfacing.** Unknown-model amber badge (#4) and
  hide-prompt-text toggle (#6, a security affordance). `PromptList.tsx`,
  `PromptDetail.tsx`.
- **WS-J: Pagination.** BUG-9 — API + frontend list pages. Coordinate contract.

### Phase 4 — Release hygiene
- **WS-K: `LICENSE` (MIT, #7), README "Production mode" + static serve (#11),
  `DATABASE_PATH` wired or removed, caps disclaimer.**

**Deferred to v2.1 (not in this release):** reviewer structured output (#8, optional
if time), Batch review (#12), README screenshots (#10).

### Suggested dependency order
```
WS-A ──► WS-B ──► WS-D
   │        └──► WS-C
   └──► WS-E ──► WS-G   (SEC-3 rule)
        WS-F (parallel, indep.)
WS-H (early, indep.) ─► WS-I, WS-J
WS-K (last)
```

---

## 5. Test strategy

**Principle:** every numeric the UI shows must be pinned by a unit test against a
synthetic fixture whose expected value was computed by hand.

| Layer | What | How |
|---|---|---|
| Parsing | `_parse_line`, `_extract_user_text`, redaction | synthetic JSONL lines (valid/malformed/missing-uuid/user/assistant/sidechain); assert exact token fields + `[REDACTED]` substitution |
| Append safety | `parse_file` offset | write a file, ingest, append a **partial** then a **completed** line, re-ingest, assert no event lost (BUG-4) |
| Cost | `compute_turn_cost(_from_usage)` | per-model hand-computed expectation within float tolerance; unknown model → `None` |
| Windows | `assign_windows` | the 5 cases in `whatcomesnext.md` #2c + a **mixed-timestamp-format** case (BUG-5) + a span-exceeds-5h case |
| Subagent rollup | `build_prompts` | fixture with a parent session + a separate sidechain session; assert subagent tokens attributed to the parent prompt (locks BUG-2 fix) |
| Settings/security | `Settings.update`, `claude_data_dir` validation | reject traversal paths; assert API key never appears in `to_dict()` nor in any DB row (SEC-3) |
| API contract | FastAPI `TestClient` | `/usage/current` shape, `/settings` never returns key, `/ingest` 409 when busy (BUG-6), pagination params |
| Migration | schema upgrade | run v0.1 DB → v2.0 migration → assert columns/`settings` table exist and no data loss |
| Frontend (light) | unknown-model badge, hide-text default | component test or a manual checklist if no FE test infra |

**CI:** add `.github/workflows/ci.yml` running `pytest` (backend) and `tsc -b`/`eslint`
(frontend) on PRs. Gate merges on green. Seed CI with a **small committed fixture DB
or fixture JSONL dir** — never the real `advisor.db`.

**Test-data hygiene:** all fixtures synthetic. Do **not** copy real transcripts into
`tests/`. Add a guard test asserting no `sk-ant-`/`ghp_` literals exist under `tests/`.

---

## 6. User-token / secret security (dedicated)

This release treats two assets as sensitive:

**(1) The transcript corpus.** It is a verbatim record of everything the user did in
Claude Code — code, file contents, and anything they pasted (which can include live
secrets). Controls for v2.0:
- **Minimize at rest:** stop persisting `raw_json` wholesale (SEC-1). Keep only
  queried columns; if a raw blob is retained, it must be redacted and opt-in.
- **Redact at the boundary:** one `_redact_secrets()` used by **both** storage and
  the review-send path (SEC-1, SEC-4).
- **Right to purge:** a maintenance route to wipe stored text while keeping metrics.
- **At-rest posture:** keep `advisor.db` gitignored (already true); document that it
  is unencrypted and recommend OS full-disk encryption; do not commit fixture data
  derived from it.

**(2) The Anthropic API key.** This is a pay-as-you-go billing credential, distinct
from the user's Pro/Max subscription (the app's whole premise). Controls:
- Already good: never returned by any route; `has_api_key` boolean only.
- **Hard rule (SEC-3):** when settings persistence lands (WS-G), the key stays in
  env / `.env` / OS keyring — **never** written to `advisor.db`. Add a test that
  greps every table for a `sk-ant-` literal and fails if found.
- The `password`-type input in `SettingsPage.tsx` is correct; keep it write-only
  (blank = keep current).

**Local-daemon threat model (SEC-2).** Because the server is unauthenticated and
binds a local port, the realistic adversary is *another local process or a browser
page making requests to `localhost:8000`*. Mitigations: bind `127.0.0.1`, tighten
CORS, allowlist `claude_data_dir` under `$HOME`, and add a loopback/local-token check
on mutating routes (`PUT /settings`, `POST /ingest`, `POST …/review`).

---

## 7. Risk register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Subagent fix (BUG-2) changes historical numbers users have seen | Med | Med | Document the correction in release notes; gate behind verified fixture; provide reingest |
| Schema/migration on a 117 MB live DB corrupts data | Low | High | Back up `advisor.db` before migrate; idempotent `IF NOT EXISTS` migrations; tested upgrade path; never `DROP` without a copy |
| Redaction regex false-positives mangle legitimate text | Med | Low | Conservative patterns; store a redaction count; unit tests per pattern |
| Dropping `raw_json` removes a column the drill-down secretly relied on | Low | Med | Grep all `SELECT *` consumers first; keep a feature flag for one release |
| Incremental rebuild (BUG-1) introduces stale aggregates | Med | Med | Keep a "full rebuild" admin route; reconcile test comparing incremental vs full |
| Parallel agent edits same files → merge conflicts / lost work | **High** (two sessions) | Med | §8 coordination protocol |
| API-key accidentally persisted to DB during WS-G | Low | High | SEC-3 grep test in CI blocks merge |
| Pagination contract change breaks frontend mid-flight | Med | Low | Land API additively (params optional, default = old behavior) then switch FE |

---

## 8. Concurrency with a parallel implementation session

A second (Sonnet) session may be editing this repo — possibly the **main worktree**
— at the same time. To avoid clobbering:

- **Branch isolation.** This sprint's work lands on a dedicated branch (e.g.
  `v2-revamp`), not directly on the default branch. If both agents must share the
  working tree, agree file ownership per workstream (the §4 "Touches" lists are
  deliberately near-disjoint: e.g. WS-B owns `parser.py`/`sessions.py`, WS-F owns
  `api.py` CORS/guards — coordinate the overlap on `api.py` between WS-C/WS-F/WS-J).
- **Safe-push discipline (per the user's standing rule).** Before every push:
  `git fetch`, verify the push is a fast-forward, and never force-push `main`. Assume
  concurrent prompts race on the remote.
- **Additive-first API changes.** Make new params optional and default to existing
  behavior so a half-updated frontend keeps working (esp. pagination WS-J).
- **Migrations are idempotent.** Use `CREATE TABLE/INDEX IF NOT EXISTS` and additive
  `ALTER TABLE`; never assume you are the only writer of the schema.
- **DB file is shared state.** Both sessions may point at the same `advisor.db`. Do
  not run destructive migrations while another session's server holds a WAL write
  lock; back up first.
- **No edits in this planning step.** This document is the only artifact produced
  here; implementation happens in a separate, reviewed change.

---

## 9. Code-review checklist (gate for every v2.0 PR)

**Correctness**
- [ ] Numbers changed? A unit test pins the new expected value (hand-computed).
- [ ] Timestamps compared/sorted on a normalized form, not raw strings (BUG-5).
- [ ] Append parser cannot lose a completed line behind a partial one (BUG-4).
- [ ] Subagent tokens roll up into the correct parent prompt; verified on a
      cross-session fixture (BUG-2).
- [ ] Rebuild is incremental OR off the request path; a full-vs-incremental
      reconciliation test passes (BUG-1).
- [ ] Ingest is mutually exclusive; concurrent calls return 409, not corruption (BUG-6).
- [ ] Detail-view turns derive from the same grouping as prompt totals (BUG-8).

**Security**
- [ ] No new code path writes the Anthropic API key to disk/DB; CI grep test green (SEC-3).
- [ ] Any text written to DB or sent to Anthropic passes `_redact_secrets()` (SEC-1, SEC-4).
- [ ] `raw_json` is not stored wholesale (or is redacted + opt-in) (SEC-1).
- [ ] `claude_data_dir` is validated/allowlisted under `$HOME`; traversal rejected (SEC-2).
- [ ] Mutating routes are loopback/local-guarded; CORS scoped to needed methods, no
      unnecessary credentials (SEC-2).
- [ ] Error responses don't leak absolute paths to the UI (SEC-5).
- [ ] No real transcript data or secret literals added under `tests/` or committed.

**Engineering hygiene**
- [ ] Migration is idempotent and backs up `advisor.db` before destructive steps.
- [ ] New API params are additive/optional; frontend still works pre-update (§8).
- [ ] `pricing.json` / `TIER_CAPS` changes carry a "notional/estimated" disclaimer.
- [ ] `pytest` + `tsc -b` + `eslint` green in CI; no decrease in coverage on the core.
- [ ] Branch is rebased on latest remote; push verified fast-forward (safe-push).
- [ ] Docs updated where behavior changed (settings persistence note, prod-serve).

---

## 10. Release feasibility ("bugfixes shippable in this release")

Every **BUG-** and **SEC-** item above is self-contained and lands within the
workstreams of §4 — none requires an architecture this sprint isn't already building:

- BUG-1/3/4/5/7 are localized parser/sessions/db edits, each pinned by a Phase-0 test.
- BUG-2 is the one item that needs a **verification spike first**; budget for the
  spike, but the fix itself is a grouping change in `sessions.py`.
- BUG-6/9 are additive API changes (lock + status; optional pagination params).
- SEC-1/4 share one redaction function; SEC-2 is config/validation; SEC-3 is a
  sequencing *constraint* on WS-G, not new infra; SEC-5 is string sanitization.

The only cross-cutting prerequisite is **Phase 0 (tests + CI)** — which is itself
listed in the existing backlog (`whatcomesnext.md` #2) and is the gate that makes the
rest safe to ship together. With Phase 0 in place, all listed fixes are feasible to
release as a single, reviewed v2.0.

---

### Appendix A — backlog → workstream map (`whatcomesnext.md`)

| # | Item | Workstream / disposition |
|---|---|---|
| 1 | Vite proxy / single origin | WS-H (in release) |
| 2 | Automated tests | WS-A (Phase 0, blocking) |
| 3 | Settings persistence | WS-G (in release, under SEC-3 rule) |
| 4 | Unknown-model amber badge | WS-I (in release) |
| 5 | Ingest progress indicator | WS-C (in release) |
| 6 | Hide-prompt-text toggle | WS-I (in release; security affordance) |
| 7 | LICENSE | WS-K (in release) |
| 8 | Reviewer structured output | optional / v2.1 |
| 9 | Secret redaction | **WS-E — promoted to release-blocking** (SEC-1) |
| 10 | README screenshots | v2.1 (post-release polish) |
| 11 | Frontend build + static serve | WS-K (in release) |
| 12 | Batch AI review | v2.1 (deferred) |

### Appendix B — files reviewed
`backend/{api,config,reviewer,parser,db,limits,sessions,pricing,export}.py`,
`frontend/src/{api.ts, pages/SettingsPage.tsx, pages/PromptDetail.tsx}`,
`pricing.json`, `requirements.txt`, `Makefile`, `frontend/package.json`,
`.env.example`, `.gitignore`, `whatcomesnext.md`, `PLAN.md` (headings), and the live
`advisor.db` (counts only).
