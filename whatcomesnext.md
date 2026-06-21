# What Comes Next

Prioritized roadmap for future Claude Code prompts on this project.
Based on the gap between PLAN.md and the current code (verified June 2026).

Items marked DONE are already in the code — do not re-build them.

---

## Do next (blocking usability or correctness)

### 1. Add a Vite proxy so the frontend is not hardcoded to port 8000

**Why:** `frontend/src/api.ts` has `baseURL: 'http://localhost:8000'` hardcoded.
PLAN.md called for a Vite proxy so all frontend fetches use `/api/...` and the
port is configured in one place. Currently changing the backend port breaks the
frontend silently.

**Suggested prompt:**
> "Add a Vite dev-server proxy to `frontend/vite.config.ts` so all requests
> to `/api` are forwarded to `http://localhost:8000`. Then update
> `frontend/src/api.ts` to use `baseURL: '/api'` instead of the hardcoded URL.
> Authoring only — do not change application logic, just the config and the
> baseURL string."

---

### 2. Write automated tests (PLAN Phase 7 — no tests exist yet)

**Why:** the parser, cost formula, and 5-hour window algorithm have no test
coverage. Bugs in these are silent and produce wrong numbers everywhere.

Three specific test suites needed, in priority order:

**a) Parser fixtures — verify token extraction from real JSONL shapes**

> "Create `tests/test_parser.py`. Write pytest tests that feed synthetic JSONL
> lines (matching the confirmed schema in PLAN.md) to `_parse_line()` and assert
> the returned dict has correct `input_tokens`, `cache_write_5m_tokens`,
> `cache_write_1h_tokens`, `cache_read_input_tokens`, and `user_text`. Include
> cases for: malformed JSON (expect None), missing uuid (expect None), user-type
> events (expect user_text populated), assistant-type events (expect model and
> usage fields populated), and isSidechain=true (expect is_sidechain=1)."

**b) Cost formula — verify math matches the pricing.json rates**

> "Create `tests/test_pricing.py`. Write pytest tests for
> `backend.pricing.compute_turn_cost`. For each model in pricing.json, compute
> an expected cost by hand using the formula in PLAN.md and assert the function
> returns that value within floating-point tolerance. Add a test for an unknown
> model ID — assert the return value is None. Add a test for
> `compute_turn_cost_from_usage` using a realistic usage dict."

**c) 5-hour window boundary algorithm**

> "Create `tests/test_sessions.py`. Write pytest tests for
> `backend.sessions.assign_windows`. Test cases must include: (1) two prompts
> 30 minutes apart — expect same window; (2) two prompts 6 hours apart — expect
> different windows; (3) prompts spanning midnight — correct window split;
> (4) a single isolated prompt — its own window with prompt_count=1;
> (5) three prompts where the first two are in the same window and a third
> arrives after a 5h gap — expect two windows with correct token totals."

---

### 3. Make settings persist across server restarts

**Why:** the Settings page says "Settings saved (in-memory; restart server to
reload from env)" — any change to data dir, tier, or cap override is lost when
the server restarts. PLAN.md specified a `settings` SQLite table for this.

**Suggested prompt:**
> "Add persistence to the Settings system. The `settings` SQLite table is
> defined in PLAN.md's schema sketch but not in the current `db.py` DDL. Add
> the table. Update `backend/config.py` `Settings.update()` to write changed
> values to that table via a new `save_settings()` function in `db.py`. Update
> `Settings.__init__()` to load overrides from the DB after reading env vars
> (DB values take precedence over env, so the UI wins on restart). Update the
> PUT /settings route docstring to reflect this. Authoring and logic changes
> to config/db only — do not change the API contract."

---

## Soon (important but not blocking day-to-day use)

### 4. Orange warning badge for unknown models in the prompt list

**Why:** PLAN.md requires an orange badge on prompt rows where the model is not
in `pricing.json`. The backend already returns `model_known: false` in the cost
breakdown for the detail view. The prompt list table does not yet use this signal
— unknown-model rows silently show `—` cost with no visual callout.

**Suggested prompt:**
> "In `frontend/src/pages/PromptList.tsx`, add an orange badge next to the model
> name in any row where the model is not in the known pricing list. The backend's
> `GET /prompts` response does not currently include `model_known`, so you will
> need to add that field to the prompts query in `backend/api.py` (join against
> the known models from pricing.json) OR compute it client-side by comparing
> `p.model` against the list returned by `GET /settings` `pricing` keys.
> Client-side is simpler. Show a small amber-background span reading 'unknown
> model' next to the model cell. Authoring of comments welcome; logic change is
> needed only in the frontend model column render."

---

### 5. Ingest progress indicator (large transcript libraries)

**Why:** PLAN.md flagged that a machine with 500+ JSONL files could take 5–30
seconds to ingest on startup. The Dashboard shows a blank "Loading usage data..."
message during this time with no progress counter.

**Suggested prompt:**
> "Add a `GET /ingest/status` route to `backend/api.py` that returns
> `{state: 'idle'|'running'|'done', files_done: int, files_total: int,
> events_indexed: int}`. Track state in a module-level dict in `api.py`
> (not in the DB — just in-process is fine). Update the startup lifespan and
> `POST /ingest` to set state to 'running' before calling `parse_all()` and
> 'done' after. In `frontend/src/pages/Dashboard.tsx`, poll `/ingest/status`
> every second while ingesting is true and display the progress counter below
> the Refresh button."

---

### 6. "Hide prompt text" toggle on prompt detail

**Why:** PLAN.md listed this as a security mitigation. Prompt text may contain
API keys, passwords, or PII the user accidentally pasted. The detail view
currently shows a collapsible preview but no explicit hide/show toggle for the
full text.

**Suggested prompt:**
> "Add a 'Hide prompt text' toggle button to `frontend/src/pages/PromptDetail.tsx`
> above the prompt text card. When hidden, replace the text content with a
> single line reading '(hidden — click Show to reveal)'. Default state should
> be shown (existing behavior). Also add a note to the `user_text` column
> comment in `backend/db.py` pointing to this UI toggle. Authoring of comments
> only in the backend; logic change only in the frontend component."

---

### 7. Add a LICENSE file

**Why:** the repo has no LICENSE. PLAN.md's README draft referenced MIT but no
license file exists. Without a license the code is technically all rights
reserved.

**Suggested prompt:**
> "Add an MIT LICENSE file to the repo root using today's date and the repo
> owner's name. Do not add placeholder text — use the standard MIT license
> boilerplate."

---

## Later (polish and advanced features)

### 8. Verify structured output in reviewer.py

**Why:** `reviewer.py` asks Claude to return JSON via a prompt instruction
("Respond with JSON only") and parses the response text. PLAN.md called for
native structured output via the Anthropic SDK's `tool_use` or `json_schema`
format (SDK v0.28+, which is already pinned in `requirements.txt`). The current
fallback approach works but can produce parse errors if Claude adds commentary.

**Suggested prompt:**
> "Review `backend/reviewer.py`. The current implementation requests JSON via
> prompt instructions and parses the text response. The Anthropic SDK v0.28+
> supports `tools` with `input_schema` to enforce structured output. Evaluate
> whether switching to a tool-based structured output call would be more reliable
> for this use case and, if yes, update the `run_review()` function accordingly.
> Keep the existing `_parse_json_response` as a fallback. Update the module
> docstring to describe the approach used."

---

### 9. Regex-based secret redaction before DB storage

**Why:** PLAN.md identified that `user_text` in the DB may contain secrets the
user accidentally pasted (API keys, passwords, bearer tokens). Currently there
is no automated detection.

**Suggested prompt:**
> "Add a `_redact_secrets(text: str) -> str` function to `backend/parser.py`
> that replaces common secret patterns with `[REDACTED]` before the text is
> stored in `user_text`. Patterns to cover: `sk-ant-[A-Za-z0-9-]+`,
> `ghp_[A-Za-z0-9]+`, `Bearer [A-Za-z0-9._-]+`, `password=\S+`,
> `api_key=\S+`. Call it inside `_extract_user_text()` before the length
> truncation. Add a note to the module docstring. Write a test in
> `tests/test_parser.py` that verifies each pattern is redacted."

---

### 10. Add screenshots to README.md

**Why:** the README has no visuals. A screenshot of the Dashboard and one of
the prompt detail AI review panel would make the project much easier to
understand at a glance.

**Suggested prompt:**
> "Take a screenshot of the Dashboard page and one of the PromptDetail AI review
> panel while the app is running. Save them to `docs/screenshot-dashboard.png`
> and `docs/screenshot-review.png`. Then update `README.md` to include them
> after the 'What it does' section using standard Markdown image syntax."

---

### 11. Frontend build and serve story

**Why:** `make frontend-build` produces `frontend/dist/` but there is no route
in `api.py` to serve those static files, and the README only covers the Vite
dev server. For anyone who wants to run the app without keeping two terminals
open, FastAPI can serve the built frontend.

**Suggested prompt:**
> "Add FastAPI static file serving for the built frontend. Mount
> `frontend/dist/` as a StaticFiles app in `backend/api.py` and add a catch-all
> route that returns `index.html` for any unmatched path (so React Router works).
> Guard the mount with `if frontend_dist.exists()` so the backend still starts
> cleanly when the frontend hasn't been built. Update README.md with a
> 'Production mode' section showing the two-step build-then-serve workflow."

---

### 12. Batch AI review for full prompt history

**Why:** PLAN.md planned a bulk-score mode using the Anthropic Batch API (50%
cost reduction) so users can back-score their entire history without clicking
review on each prompt individually. This is not yet implemented.

**Suggested prompt:**
> "Add a `POST /prompts/batch-review` route to `backend/api.py` and a
> corresponding `run_batch_review()` function to `backend/reviewer.py` that
> submits unreviewed prompts to the Anthropic Batch API
> (`client.beta.messages.batches.create`). Accept an optional `?model=` param
> and an optional `?limit=` param (default 100). Return a batch ID so the user
> can poll status. Add a 'Batch review' button to the PromptList page that
> calls this route and shows the returned batch ID. Note the 50% cost discount
> in the button tooltip."
