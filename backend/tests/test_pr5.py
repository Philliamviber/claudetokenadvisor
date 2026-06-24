"""
Tests for PR5: repo_name and context_tokens_estimate columns on events.

Acceptance criteria:
- repo_name = last segment of cwd (Windows and Unix paths).
- context_tokens_estimate = input_tokens + cache_read + cache_5m + cache_1h
  for assistant turns; NULL for user/system/summary turns.
- Both columns populate on re-ingest; migration is additive and idempotent.
"""
import json
import sqlite3
import tempfile
from pathlib import Path

import pytest

from backend.parser import _parse_line, _extract_repo_name
from backend.db import init_db, upsert_event, get_conn, _run_migrations

FIXTURE_DIR = Path(__file__).parent / "fixtures"


# ── _extract_repo_name unit tests ─────────────────────────────────────────────

class TestExtractRepoName:
    def test_unix_path(self):
        assert _extract_repo_name("/home/user/myproject") == "myproject"

    def test_windows_path(self):
        assert _extract_repo_name("C:\\Data\\repo\\aijobparser") == "aijobparser"

    def test_windows_path_forward_slashes(self):
        assert _extract_repo_name("C:/Data/repo/claudetokenadvisor") == "claudetokenadvisor"

    def test_single_segment(self):
        assert _extract_repo_name("myrepo") == "myrepo"

    def test_none_returns_none(self):
        assert _extract_repo_name(None) is None

    def test_empty_string_returns_none(self):
        assert _extract_repo_name("") is None

    def test_trailing_slash_ignored(self):
        # PurePosixPath("a/b/").name == "b"
        assert _extract_repo_name("/home/user/project/") == "project"


# ── context_tokens_estimate formula via _parse_line ───────────────────────────

class TestContextTokensEstimate:
    def _make_line(self, event_type="assistant", uuid="e-001", session="s-001",
                   input_t=0, output_t=0, cache_read=0, cache_5m=0, cache_1h=0,
                   model="claude-sonnet-4-6") -> str:
        obj = {
            "type": event_type,
            "uuid": uuid,
            "sessionId": session,
            "timestamp": "2026-06-24T10:00:00Z",
        }
        if event_type == "assistant":
            obj["message"] = {
                "model": model,
                "usage": {
                    "input_tokens": input_t,
                    "output_tokens": output_t,
                    "cache_read_input_tokens": cache_read,
                    "cache_creation": {
                        "ephemeral_5m_input_tokens": cache_5m,
                        "ephemeral_1h_input_tokens": cache_1h,
                    },
                },
            }
        else:
            obj["message"] = {"content": "hi"} if event_type == "user" else {}
        return json.dumps(obj)

    def test_assistant_input_only(self):
        line = self._make_line(input_t=100)
        result = _parse_line(line, "f.jsonl")
        assert result["context_tokens_estimate"] == 100

    def test_assistant_full_mix(self):
        # input=100, cache_read=200, cache_5m=300, cache_1h=400 => 1000
        line = self._make_line(input_t=100, cache_read=200, cache_5m=300, cache_1h=400)
        result = _parse_line(line, "f.jsonl")
        assert result["context_tokens_estimate"] == 1000

    def test_assistant_zero_tokens(self):
        line = self._make_line()
        result = _parse_line(line, "f.jsonl")
        assert result["context_tokens_estimate"] == 0

    def test_user_turn_is_null(self):
        line = self._make_line(event_type="user")
        result = _parse_line(line, "f.jsonl")
        assert result["context_tokens_estimate"] is None

    def test_system_turn_is_null(self):
        line = json.dumps({
            "type": "system",
            "uuid": "sys-001",
            "sessionId": "s-001",
            "timestamp": "2026-06-24T10:00:00Z",
            "message": {},
        })
        result = _parse_line(line, "f.jsonl")
        assert result["context_tokens_estimate"] is None

    def test_summary_turn_is_null(self):
        line = json.dumps({
            "type": "summary",
            "uuid": "sum-001",
            "sessionId": "s-001",
            "timestamp": "2026-06-24T10:00:00Z",
            "message": {},
        })
        result = _parse_line(line, "f.jsonl")
        assert result["context_tokens_estimate"] is None


# ── repo_name derivation via _parse_line ──────────────────────────────────────

class TestRepoNameFromParseLine:
    def test_windows_cwd_yields_last_segment(self):
        line = json.dumps({
            "type": "user",
            "uuid": "u-win-001",
            "sessionId": "s-001",
            "timestamp": "2026-06-24T10:00:00Z",
            "cwd": "C:\\Data\\repo\\aijobparser",
            "message": {"content": "hi"},
        })
        result = _parse_line(line, "f.jsonl")
        assert result["repo_name"] == "aijobparser"

    def test_unix_cwd_yields_last_segment(self):
        line = json.dumps({
            "type": "user",
            "uuid": "u-unix-001",
            "sessionId": "s-001",
            "timestamp": "2026-06-24T10:00:00Z",
            "cwd": "/home/user/project",
            "message": {"content": "hi"},
        })
        result = _parse_line(line, "f.jsonl")
        assert result["repo_name"] == "project"

    def test_no_cwd_yields_none(self):
        line = json.dumps({
            "type": "user",
            "uuid": "u-nocwd-001",
            "sessionId": "s-001",
            "timestamp": "2026-06-24T10:00:00Z",
            "message": {"content": "hi"},
        })
        result = _parse_line(line, "f.jsonl")
        assert result["repo_name"] is None


# ── Fixture round-trip: verify both columns populate on re-ingest ─────────────

class TestPR5FixtureRoundTrip:
    """Parse session_pr5.jsonl and verify repo_name + context_tokens_estimate."""

    def _parse_fixture(self, filename: str) -> list[dict]:
        path = FIXTURE_DIR / filename
        results = []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                parsed = _parse_line(line, str(path))
                if parsed:
                    results.append(parsed)
        return results

    def test_windows_cwd_repo_name(self):
        events = self._parse_fixture("session_pr5.jsonl")
        win_events = [e for e in events if (e.get("cwd") or "").startswith("C:\\")]
        assert len(win_events) >= 1
        for e in win_events:
            assert e["repo_name"] == "aijobparser"

    def test_unix_cwd_repo_name(self):
        events = self._parse_fixture("session_pr5.jsonl")
        unix_events = [e for e in events if (e.get("cwd") or "").startswith("/")]
        assert len(unix_events) >= 1
        for e in unix_events:
            assert e["repo_name"] == "myproject"

    def test_no_cwd_repo_name_is_none(self):
        events = self._parse_fixture("session_pr5.jsonl")
        no_cwd = [e for e in events if not e.get("cwd")]
        assert any(e["repo_name"] is None for e in no_cwd)

    def test_assistant_context_estimate_full_mix(self):
        # pr5-asst-001: input=100, cache_read=200, cache_5m=300, cache_1h=400 => 1000
        events = self._parse_fixture("session_pr5.jsonl")
        ev = next(e for e in events if e["uuid"] == "pr5-asst-001")
        assert ev["context_tokens_estimate"] == 1000

    def test_assistant_no_cache_context_estimate(self):
        # pr5-asst-002: haiku, input=50, all cache=0 => 50
        events = self._parse_fixture("session_pr5.jsonl")
        ev = next(e for e in events if e["uuid"] == "pr5-asst-002")
        assert ev["context_tokens_estimate"] == 50

    def test_user_events_context_estimate_is_null(self):
        events = self._parse_fixture("session_pr5.jsonl")
        user_events = [e for e in events if e["event_type"] == "user"]
        assert all(e["context_tokens_estimate"] is None for e in user_events)


# ── DB migration idempotency ──────────────────────────────────────────────────

class TestMigrationIdempotency:
    """Running _run_migrations twice on the same DB must not raise."""

    def test_run_migrations_twice_is_safe(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        # Apply full DDL first
        from backend.db import DDL
        conn.executescript(DDL)
        conn.commit()
        # Run migrations once
        _run_migrations(conn)
        # Run again — must not raise
        _run_migrations(conn)
        # Verify columns exist
        cols = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
        assert "repo_name" in cols
        assert "context_tokens_estimate" in cols
        conn.close()

    def test_columns_present_after_init(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        import os
        from unittest.mock import patch
        from backend import config as cfg
        original = cfg.DB_PATH
        cfg.DB_PATH = Path(db_path)
        try:
            from backend.db import init_db
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            from backend.db import DDL
            conn.executescript(DDL)
            conn.commit()
            _run_migrations(conn)
            cols = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
            assert "repo_name" in cols
            assert "context_tokens_estimate" in cols
            conn.close()
        finally:
            cfg.DB_PATH = original

    def test_upsert_event_with_new_columns(self):
        """upsert_event must accept and store repo_name + context_tokens_estimate."""
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        from backend.db import DDL
        conn.executescript(DDL)
        conn.commit()
        _run_migrations(conn)
        event = {
            "uuid": "test-upsert-001",
            "request_id": "req-001",
            "session_id": "sess-001",
            "file_path": "test.jsonl",
            "event_type": "assistant",
            "timestamp": "2026-06-24T10:00:00+00:00",
            "model": "claude-sonnet-4-6",
            "is_sidechain": 0,
            "cwd": "C:\\Data\\repo\\myrepo",
            "git_branch": "main",
            "version": "1.0.0",
            "entrypoint": None,
            "user_type": None,
            "parent_uuid": None,
            "input_tokens": 100,
            "output_tokens": 50,
            "cache_read_input_tokens": 200,
            "cache_write_5m_tokens": 300,
            "cache_write_1h_tokens": 400,
            "notional_cost": 0.001,
            "repo_name": "myrepo",
            "context_tokens_estimate": 1000,
            "user_text": None,
            "raw_json": "{}",
        }
        upsert_event(conn, event)
        conn.commit()
        row = conn.execute(
            "SELECT repo_name, context_tokens_estimate FROM events WHERE uuid = ?",
            ("test-upsert-001",)
        ).fetchone()
        assert row["repo_name"] == "myrepo"
        assert row["context_tokens_estimate"] == 1000
        conn.close()
