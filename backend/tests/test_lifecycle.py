"""
PR1: lifecycle session filtering tests.

Acceptance:
  - zero-token session is flagged is_lifecycle=1
  - excluded by default from /sessions
  - included when ?include_lifecycle=true
  - /stats returns integer lifecycle_count
  - totals differ with/without lifecycle flag
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.db as db_module
from backend.db import init_db, upsert_session
from backend.sessions import build_cc_sessions


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    """Redirect DB to a temp file and initialise schema."""
    db_path = tmp_path / "test_lifecycle.db"
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    init_db()
    yield db_path


@pytest.fixture()
def client(tmp_db):
    """TestClient wired to the temp DB (no startup ingest)."""
    from backend.api import app
    # Override lifespan so we don't parse real transcripts on startup
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def noop_lifespan(a):
        yield

    app.router.lifespan_context = noop_lifespan
    return TestClient(app, raise_server_exceptions=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_events(session_id: str, output_tokens: int, notional_cost):
    """Minimal event list for build_cc_sessions."""
    return [
        {
            "uuid": f"{session_id}-u1",
            "session_id": session_id,
            "file_path": f"/tmp/{session_id}.jsonl",
            "event_type": "user",
            "timestamp": "2024-01-01T00:00:00+00:00",
            "is_sidechain": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_input_tokens": 0,
            "cache_write_5m_tokens": 0,
            "cache_write_1h_tokens": 0,
            "notional_cost": None,
            "cwd": None,
            "git_branch": None,
        },
        {
            "uuid": f"{session_id}-a1",
            "session_id": session_id,
            "file_path": f"/tmp/{session_id}.jsonl",
            "event_type": "assistant",
            "timestamp": "2024-01-01T00:01:00+00:00",
            "is_sidechain": 0,
            "input_tokens": 10,
            "output_tokens": output_tokens,
            "cache_read_input_tokens": 0,
            "cache_write_5m_tokens": 0,
            "cache_write_1h_tokens": 0,
            "notional_cost": notional_cost,
            "cwd": None,
            "git_branch": None,
        },
    ]


# ---------------------------------------------------------------------------
# Unit tests: build_cc_sessions marks is_lifecycle
# ---------------------------------------------------------------------------

class TestLifecycleFlagUnit:
    def test_zero_output_no_cost_is_lifecycle(self):
        events = _make_events("sid-lc", output_tokens=0, notional_cost=None)
        sessions = build_cc_sessions(events)
        assert len(sessions) == 1
        assert sessions[0]["is_lifecycle"] == 1

    def test_zero_output_zero_cost_is_lifecycle(self):
        events = _make_events("sid-lc2", output_tokens=0, notional_cost=0.0)
        sessions = build_cc_sessions(events)
        assert sessions[0]["is_lifecycle"] == 1

    def test_nonzero_output_not_lifecycle(self):
        events = _make_events("sid-real", output_tokens=50, notional_cost=0.001)
        sessions = build_cc_sessions(events)
        assert sessions[0]["is_lifecycle"] == 0

    def test_nonzero_output_no_cost_not_lifecycle(self):
        # output tokens > 0 even if cost unknown → not lifecycle
        events = _make_events("sid-real2", output_tokens=10, notional_cost=None)
        sessions = build_cc_sessions(events)
        assert sessions[0]["is_lifecycle"] == 0


# ---------------------------------------------------------------------------
# Integration tests via TestClient
# ---------------------------------------------------------------------------

class TestLifecycleAPI:
    def _seed(self, tmp_db):
        """Insert one real session and one lifecycle session."""
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        upsert_session(conn, {
            "session_id": "real-sid",
            "file_path": "/tmp/real.jsonl",
            "cwd": None, "git_branch": None,
            "start_time": "2024-01-01T00:00:00",
            "end_time": "2024-01-01T01:00:00",
            "event_count": 2,
            "total_input_tokens": 10,
            "total_output_tokens": 50,
            "total_cache_read_tokens": 0,
            "total_cache_write_5m_tokens": 0,
            "total_cache_write_1h_tokens": 0,
            "notional_cost": 0.001,
            "is_lifecycle": 0,
        })
        upsert_session(conn, {
            "session_id": "lc-sid",
            "file_path": "/tmp/lc.jsonl",
            "cwd": None, "git_branch": None,
            "start_time": "2024-01-01T00:00:00",
            "end_time": "2024-01-01T00:00:01",
            "event_count": 1,
            "total_input_tokens": 0,
            "total_output_tokens": 0,
            "total_cache_read_tokens": 0,
            "total_cache_write_5m_tokens": 0,
            "total_cache_write_1h_tokens": 0,
            "notional_cost": None,
            "is_lifecycle": 1,
        })
        conn.commit()
        conn.close()

    def test_sessions_excludes_lifecycle_by_default(self, tmp_db, client):
        self._seed(tmp_db)
        r = client.get("/sessions")
        assert r.status_code == 200
        ids = [s["session_id"] for s in r.json()["sessions"]]
        assert "real-sid" in ids
        assert "lc-sid" not in ids

    def test_sessions_includes_lifecycle_when_flagged(self, tmp_db, client):
        self._seed(tmp_db)
        r = client.get("/sessions", params={"include_lifecycle": "true"})
        assert r.status_code == 200
        ids = [s["session_id"] for s in r.json()["sessions"]]
        assert "real-sid" in ids
        assert "lc-sid" in ids

    def test_sessions_default_fewer_than_include(self, tmp_db, client):
        self._seed(tmp_db)
        r_default = client.get("/sessions")
        r_all = client.get("/sessions", params={"include_lifecycle": "true"})
        assert r_default.status_code == 200
        assert r_all.status_code == 200
        assert len(r_default.json()["sessions"]) < len(r_all.json()["sessions"])

    def test_stats_returns_lifecycle_count(self, tmp_db, client):
        self._seed(tmp_db)
        r = client.get("/stats")
        assert r.status_code == 200
        body = r.json()
        assert "lifecycle_count" in body
        assert isinstance(body["lifecycle_count"], int)
        assert body["lifecycle_count"] == 1

    def test_stats_lifecycle_count_is_always_total(self, tmp_db, client):
        self._seed(tmp_db)
        r_default = client.get("/stats")
        r_include = client.get("/stats", params={"include_lifecycle": "true"})
        assert r_default.json()["lifecycle_count"] == r_include.json()["lifecycle_count"] == 1

    def test_db_migration_idempotent(self, tmp_db):
        """Running init_db twice must not error (column already exists)."""
        init_db()
        init_db()  # second call — no-op
