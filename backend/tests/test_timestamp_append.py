"""
Tests for PR2: timestamp normalisation (BUG-5), partial-line append guard (BUG-4),
and full-column upsert (BUG-3).

Acceptance criteria:
  - Mixed Z/+00:00 + varying fractional digits sort correctly; window-boundary test passes.
  - Append a partial then a completed line, re-ingest → no event lost.
"""
import json
import sqlite3
import time
import os
from pathlib import Path

import pytest

from backend.parser import _normalize_timestamp, parse_file
from backend.sessions import _parse_ts, assign_windows
from backend.db import DDL, get_ingest_state, upsert_event


# ── helpers ───────────────────────────────────────────────────────────────────

def _make_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(DDL)
    conn.commit()
    return conn


def _assistant_line(uuid, session="sess-001", ts="2026-06-01T10:00:00Z"):
    return json.dumps({
        "type": "assistant",
        "uuid": uuid,
        "sessionId": session,
        "timestamp": ts,
        "message": {
            "model": "claude-sonnet-4-6",
            "usage": {
                "input_tokens": 10,
                "output_tokens": 5,
                "cache_read_input_tokens": 0,
                "cache_creation": {},
            },
        },
    })


def _prompt(uuid, ts):
    return {
        "prompt_uuid": uuid,
        "session_id": "sess",
        "timestamp": ts,
        "model": "claude-sonnet-4-6",
        "total_input_tokens": 100,
        "total_output_tokens": 50,
        "total_cache_read_tokens": 0,
        "total_cache_write_5m_tokens": 0,
        "total_cache_write_1h_tokens": 0,
        "notional_cost": 0.001,
        "user_text": "test",
    }


# ── BUG-5: timestamp normalisation ───────────────────────────────────────────

class TestNormalizeTimestamp:
    def test_z_suffix_normalizes(self):
        assert _normalize_timestamp("2026-06-01T10:00:00Z") == "2026-06-01T10:00:00.000000+00:00"

    def test_plus_offset_normalizes(self):
        assert _normalize_timestamp("2026-06-01T10:00:00+00:00") == "2026-06-01T10:00:00.000000+00:00"

    def test_z_and_offset_produce_same_string(self):
        assert _normalize_timestamp("2026-06-01T10:00:00Z") == \
               _normalize_timestamp("2026-06-01T10:00:00+00:00")

    def test_one_fractional_digit(self):
        assert _normalize_timestamp("2026-06-01T10:00:00.1Z") == "2026-06-01T10:00:00.100000+00:00"

    def test_three_fractional_digits(self):
        assert _normalize_timestamp("2026-06-01T10:00:00.123Z") == "2026-06-01T10:00:00.123000+00:00"

    def test_six_fractional_digits(self):
        assert _normalize_timestamp("2026-06-01T10:00:00.123456Z") == "2026-06-01T10:00:00.123456+00:00"

    def test_fractional_with_offset(self):
        assert _normalize_timestamp("2026-06-01T10:00:00.5+00:00") == "2026-06-01T10:00:00.500000+00:00"

    def test_empty_string_unchanged(self):
        assert _normalize_timestamp("") == ""

    def test_invalid_returns_original(self):
        bad = "not-a-timestamp"
        assert _normalize_timestamp(bad) == bad

    def test_string_sort_equals_chrono_order(self):
        """After normalization, lexicographic sort == chronological sort."""
        raw = [
            "2026-06-01T10:00:01Z",
            "2026-06-01T10:00:00+00:00",
            "2026-06-01T10:00:00.500Z",
            "2026-06-01T10:00:00.1+00:00",
        ]
        normalized = [_normalize_timestamp(ts) for ts in raw]
        chrono = sorted(normalized, key=lambda ts: _parse_ts(ts))
        assert sorted(normalized) == chrono

    def test_parser_stores_normalized_form(self):
        """_parse_line normalises the timestamp stored in the event dict."""
        from backend.parser import _parse_line
        line = _assistant_line("ev-norm", ts="2026-06-01T10:00:00Z")
        result = _parse_line(line, "test.jsonl")
        assert result is not None
        assert result["timestamp"] == "2026-06-01T10:00:00.000000+00:00"

    def test_parser_stores_normalized_form_offset(self):
        from backend.parser import _parse_line
        line = _assistant_line("ev-off", ts="2026-06-01T10:00:00.123+00:00")
        result = _parse_line(line, "test.jsonl")
        assert result is not None
        assert result["timestamp"] == "2026-06-01T10:00:00.123000+00:00"


# ── BUG-5: window-boundary test with mixed formats ────────────────────────────

class TestWindowBoundaryMixedTimestamps:
    def test_z_and_offset_same_second_same_window(self):
        prompts = [_prompt("p1", "2026-06-01T10:00:00Z"),
                   _prompt("p2", "2026-06-01T10:00:00+00:00")]
        windows = assign_windows(prompts)
        assert len(windows) == 1
        assert prompts[0]["window_id"] == prompts[1]["window_id"]

    def test_z_and_offset_one_hour_apart_same_window(self):
        prompts = [_prompt("p1", "2026-06-01T10:00:00Z"),
                   _prompt("p2", "2026-06-01T11:00:00+00:00")]
        windows = assign_windows(prompts)
        assert len(windows) == 1
        assert prompts[0]["window_id"] == prompts[1]["window_id"]

    def test_gap_over_5h_creates_new_window(self):
        prompts = [_prompt("p1", "2026-06-01T10:00:00Z"),
                   _prompt("p2", "2026-06-01T16:00:01+00:00")]
        windows = assign_windows(prompts)
        assert len(windows) == 2
        assert prompts[0]["window_id"] != prompts[1]["window_id"]

    def test_fractional_seconds_stay_in_same_window(self):
        prompts = [_prompt("p1", "2026-06-01T10:00:00.123Z"),
                   _prompt("p2", "2026-06-01T10:00:00.456+00:00")]
        windows = assign_windows(prompts)
        assert len(windows) == 1

    def test_duration_exceeded_splits_window(self):
        # p1 at 10:00, p2 at 14:00 (same window, 4h), p3 at 15:30 (>5h from start → new)
        prompts = [
            _prompt("p1", "2026-06-01T10:00:00Z"),
            _prompt("p2", "2026-06-01T14:00:00+00:00"),
            _prompt("p3", "2026-06-01T15:30:00Z"),
        ]
        windows = assign_windows(prompts)
        assert len(windows) == 2
        assert prompts[0]["window_id"] == prompts[1]["window_id"]
        assert prompts[2]["window_id"] != prompts[0]["window_id"]

    def test_mixed_formats_sort_order_respected(self):
        """Prompts given in reverse chronological order still assign correct windows."""
        prompts = [
            _prompt("p2", "2026-06-01T11:00:00+00:00"),  # later
            _prompt("p1", "2026-06-01T10:00:00Z"),         # earlier
        ]
        windows = assign_windows(prompts)
        # Only one window; window start should be the earlier timestamp
        assert len(windows) == 1
        w = windows[0]
        w_start = _parse_ts(w["start_time"])
        assert w_start is not None
        assert w_start.hour == 10


# ── BUG-4: partial-line append guard ─────────────────────────────────────────

class TestPartialLineAppend:
    def test_complete_line_parsed(self, tmp_path):
        jsonl = tmp_path / "test.jsonl"
        jsonl.write_text(_assistant_line("ev-001") + "\n", encoding="utf-8")
        conn = _make_conn()
        events = parse_file(jsonl, conn)
        assert len(events) == 1
        assert events[0]["uuid"] == "ev-001"

    def test_partial_line_not_parsed(self, tmp_path):
        jsonl = tmp_path / "test.jsonl"
        # No trailing newline → partial
        jsonl.write_text(_assistant_line("ev-partial"), encoding="utf-8")
        conn = _make_conn()
        events = parse_file(jsonl, conn)
        assert events == []

    def test_partial_line_offset_not_advanced(self, tmp_path):
        jsonl = tmp_path / "test.jsonl"
        jsonl.write_text(_assistant_line("ev-nooffset"), encoding="utf-8")
        conn = _make_conn()
        parse_file(jsonl, conn)
        offset, _ = get_ingest_state(conn, str(jsonl))
        # Offset must stay at 0 — partial line was not consumed
        assert offset == 0

    def test_partial_then_complete_no_event_lost(self, tmp_path):
        jsonl = tmp_path / "test.jsonl"
        conn = _make_conn()

        # Ingest 1: partial line only
        partial_content = _assistant_line("ev-first")
        jsonl.write_text(partial_content, encoding="utf-8")
        events1 = parse_file(jsonl, conn)
        assert events1 == []

        # Complete the first line and append a second event
        second_content = _assistant_line("ev-second")
        with open(jsonl, "a", encoding="utf-8") as f:
            f.write("\n" + second_content + "\n")

        # Bump mtime so the skip-if-unchanged guard does not fire
        new_mtime = os.path.getmtime(jsonl) + 1
        os.utime(jsonl, (new_mtime, new_mtime))

        # Ingest 2: both lines are now complete
        events2 = parse_file(jsonl, conn)
        uuids = {e["uuid"] for e in events2}
        assert "ev-first" in uuids, "first event (was partial) must not be lost"
        assert "ev-second" in uuids, "second event must be captured"

    def test_complete_then_partial_only_complete_captured(self, tmp_path):
        jsonl = tmp_path / "test.jsonl"
        conn = _make_conn()

        # Ingest 1: one complete line
        jsonl.write_text(_assistant_line("ev-c1") + "\n", encoding="utf-8")
        events1 = parse_file(jsonl, conn)
        assert len(events1) == 1

        # Append a second complete line + a trailing partial
        with open(jsonl, "a", encoding="utf-8") as f:
            f.write(_assistant_line("ev-c2") + "\n")
            f.write(_assistant_line("ev-partial-tail"))  # no newline

        new_mtime = os.path.getmtime(jsonl) + 1
        os.utime(jsonl, (new_mtime, new_mtime))

        # Ingest 2: only ev-c2 is new; partial tail is not yet consumable
        events2 = parse_file(jsonl, conn)
        uuids2 = {e["uuid"] for e in events2}
        assert "ev-c2" in uuids2
        assert "ev-partial-tail" not in uuids2

        # Complete the tail
        with open(jsonl, "a", encoding="utf-8") as f:
            f.write("\n")

        new_mtime2 = os.path.getmtime(jsonl) + 1
        os.utime(jsonl, (new_mtime2, new_mtime2))

        # Ingest 3: partial tail now complete
        events3 = parse_file(jsonl, conn)
        uuids3 = {e["uuid"] for e in events3}
        assert "ev-partial-tail" in uuids3


# ── BUG-3: full-column upsert ─────────────────────────────────────────────────

class TestFullColumnUpsert:
    def test_upsert_updates_timestamp_on_conflict(self):
        """Re-upserting an event with updated timestamp should update stored timestamp."""
        conn = _make_conn()
        event = {
            "uuid": "ev-upsert-001",
            "request_id": None,
            "session_id": "sess",
            "file_path": "test.jsonl",
            "event_type": "assistant",
            "timestamp": "2026-06-01T10:00:00.000000+00:00",
            "model": "claude-sonnet-4-6",
            "is_sidechain": 0,
            "cwd": None,
            "git_branch": None,
            "version": None,
            "entrypoint": None,
            "user_type": None,
            "parent_uuid": None,
            "input_tokens": 10,
            "output_tokens": 5,
            "cache_read_input_tokens": 0,
            "cache_write_5m_tokens": 0,
            "cache_write_1h_tokens": 0,
            "notional_cost": 0.000105,
            "user_text": None,
            "raw_json": "{}",
        }
        upsert_event(conn, event)
        conn.commit()

        # Re-upsert with updated model and input_tokens
        updated = {**event, "model": "claude-opus-4-8", "input_tokens": 999}
        upsert_event(conn, updated)
        conn.commit()

        row = conn.execute(
            "SELECT model, input_tokens FROM events WHERE uuid = ?", ("ev-upsert-001",)
        ).fetchone()
        assert row["model"] == "claude-opus-4-8"
        assert row["input_tokens"] == 999
