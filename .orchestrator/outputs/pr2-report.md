# PR2 Audit Report — Timestamp + Append + Upsert Hardening

## Commit

| Item | Value |
|---|---|
| Branch | `advisor-v2` |
| Commit SHA | `958d44c` |
| Files changed | `backend/parser.py`, `backend/db.py`, `backend/sessions.py`, `backend/api.py`, `backend/tests/test_timestamp_append.py` |

---

## Scope implemented

### BUG-5 / CTA-004 — Timestamp normalisation

**`backend/parser.py`**
- Added `_normalize_timestamp(ts: str) -> str`.  Parses any ISO-8601 UTC string
  (`Z` suffix, `+00:00` offset, 0–6 fractional digits) and re-emits it as
  `YYYY-MM-DDTHH:MM:SS.ffffff+00:00` using `strftime('%Y-%m-%dT%H:%M:%S.%f+00:00')`.
  This fixed-width, fixed-suffix form is lexicographically sortable — `str1 < str2`
  iff `datetime1 < datetime2`.
- Applied in `_parse_line`: the `timestamp` field stored in every event dict is now
  the canonical form.  SQL `ORDER BY timestamp` and Python `sorted(key=lambda …)` both
  work correctly without a secondary parse step.

**`backend/sessions.py`**
- Added `_ts_key(ts_str)` helper returning the parsed `datetime` (or epoch sentinel).
- Replaced all three `sorted(…, key=lambda e: e.get("timestamp",""))` calls with
  `sorted(…, key=lambda e: _ts_key(e.get("timestamp","")))`.  This handles any
  pre-normalisation rows already in the DB without a one-time migration.

### BUG-4 — Partial-line append guard

**`backend/parser.py` — `parse_file`**
- Replaced the single `f.tell()` at loop end with `last_complete_pos` that only
  advances when `line.endswith('\n')`.
- `new_offset = last_complete_pos`: the DB's `ingest_state.last_offset` is never
  set past an un-newline-terminated tail.
- State (`set_ingest_state`) is written only when `new_offset > last_offset` so a
  file with a pure partial tail never records a stale mtime that would suppress
  re-reading.

### BUG-3 / CTA-005 — Full-column upsert + force-reparse path

**`backend/db.py`**
- `upsert_event` ON CONFLICT DO UPDATE now covers every column (not just
  `notional_cost` + `model`).  A re-parse delivers a fully current row.
- Added `reset_ingest_state(conn, file_path=None)` — deletes one file's state or
  all states so the next `parse_file` call re-reads from byte 0.

**`backend/parser.py` — `parse_all`**
- Added `force_reparse: bool = False`.  When `True`, calls `reset_ingest_state`
  before the file walk.

**`backend/api.py`**
- Added `POST /ingest/force-reparse` route that calls `parse_all(force_reparse=True)`
  followed by `rebuild_all()`.

---

## Acceptance criteria

### 1. Mixed `Z`/`+00:00` + varying fractional digits sort correctly; window-boundary test passes

Covered by `TestNormalizeTimestamp` and `TestWindowBoundaryMixedTimestamps` in
`backend/tests/test_timestamp_append.py`:

- `test_z_and_offset_produce_same_string` — `Z` and `+00:00` for the same instant
  normalise to the same string.
- `test_string_sort_equals_chrono_order` — asserts `sorted(normalized) == chrono_sorted`.
- `test_z_and_offset_same_second_same_window` / `test_z_and_offset_one_hour_apart_same_window`
  — both inside the 5-hour window boundary.
- `test_gap_over_5h_creates_new_window` — gap > 5h correctly opens a second window.
- `test_duration_exceeded_splits_window` — span > 5h splits into two windows.
- `test_mixed_formats_sort_order_respected` — prompts given in reverse chronological
  order are sorted correctly before window assignment.

### 2. Append a partial then a completed line, re-ingest → no event lost

Covered by `TestPartialLineAppend`:

- `test_partial_line_not_parsed` — partial line (no `\n`) produces zero events.
- `test_partial_line_offset_not_advanced` — `ingest_state.last_offset` stays 0 after a
  pure-partial ingest.
- `test_partial_then_complete_no_event_lost` — after completing the partial and
  appending a second event, re-ingest yields both UUIDs (`ev-first`, `ev-second`).
- `test_complete_then_partial_only_complete_captured` — trailing partial not consumed
  until `\n` appended in a third ingest pass.

---

## Deviations

None.  All three bugs (BUG-3/4/5) addressed in one commit as specified.

---

## What PR3 must know

1. **Timestamps in the DB** — new events are stored with the canonical
   `YYYY-MM-DDTHH:MM:SS.ffffff+00:00` form.  Rows ingested before this PR retain
   whatever format was stored at the time; the `_ts_key` sort in `sessions.py`
   handles both.  PR3 may optionally add a one-time migration `UPDATE events SET
   timestamp = normalize(timestamp)` if it rebuilds the schema, but it is not
   required for correctness.

2. **Force-reparse endpoint** — `POST /ingest/force-reparse` is now live.  PR3's
   incremental-rebuild and ingest-lock work can rely on this as the "wipe and start
   over" escape hatch without adding its own reset logic.

3. **`parse_file` contract** — the function now commits state only when
   `new_offset > last_offset`.  The ingest lock PR3 adds (BUG-6) must guard the
   whole `parse_all → rebuild_all` call, not just `parse_all`.
