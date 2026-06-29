"""
PR4 — FR-007: Cache economics route tests.

Acceptance:
  - GET /cache-economics returns a numeric cache_hit_ratio
  - Hand-computed cache_hit_ratio = cache_read / (input + cache_read)
  - fresh_session_count = sessions with zero cache reads
  - GET /runs/{run_id} includes cache_economics block
  - cache_hit_ratio is numeric (not null) in both routes
"""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

import backend.db as db_module
from backend.db import init_db, upsert_session, upsert_prompt
from backend.runs import reconstruct_runs


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cache_econ.db"
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    init_db()
    yield db_path


@pytest.fixture()
def client(tmp_db):
    from backend.api import app

    @asynccontextmanager
    async def noop_lifespan(a):
        yield

    app.router.lifespan_context = noop_lifespan
    return TestClient(app, raise_server_exceptions=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_session(session_id, start_offset_m=0, cost=0.10, is_lifecycle=0):
    return {
        "session_id":   session_id,
        "file_path":    f"/tmp/{session_id}.jsonl",
        "cwd":          "/repo/myrepo",
        "git_branch":   "main",
        "start_time":   f"2026-01-01T0{start_offset_m // 60:01d}:{start_offset_m % 60:02d}:00+00:00",
        "end_time":     f"2026-01-01T0{(start_offset_m + 10) // 60:01d}:{(start_offset_m + 10) % 60:02d}:00+00:00",
        "event_count":  3,
        "total_input_tokens":          1000,
        "total_output_tokens":         200,
        "total_cache_read_tokens":     0,
        "total_cache_write_5m_tokens": 0,
        "total_cache_write_1h_tokens": 0,
        "notional_cost": cost,
        "is_lifecycle":  is_lifecycle,
    }


def _make_prompt(prompt_uuid, session_id, cache_read, input_tok, cw5=0, cw1=0,
                 timestamp="2026-01-01T00:01:00+00:00"):
    return {
        "prompt_uuid":                 prompt_uuid,
        "session_id":                  session_id,
        "window_id":                   None,
        "timestamp":                   timestamp,
        "model":                       "claude-sonnet-4-6",
        "total_input_tokens":          input_tok,
        "total_output_tokens":         100,
        "total_cache_read_tokens":     cache_read,
        "total_cache_write_5m_tokens": cw5,
        "total_cache_write_1h_tokens": cw1,
        "subagent_input_tokens":       0,
        "subagent_output_tokens":      0,
        "notional_cost":               0.001,
        "user_text":                   "test",
    }


def _seed_two_sessions(tmp_db):
    """
    Session A: cache_read=1000, input=4000, cw5=200 (has cache)
    Session B: cache_read=0, input=2000, cw5=500 (fresh — no cache hits)

    Expected:
      cache_read_tokens    = 1000
      total_input_tokens   = 6000
      cache_hit_ratio      = 1000 / (6000 + 1000) = 0.1429 (rounded to 4 dp)
      fresh_session_count  = 1 (session B)
    """
    conn = sqlite3.connect(str(tmp_db))
    conn.row_factory = sqlite3.Row

    upsert_session(conn, _make_session("sess-A", start_offset_m=0))
    upsert_session(conn, _make_session("sess-B", start_offset_m=15))

    upsert_prompt(conn, _make_prompt("p-A1", "sess-A",
                                     cache_read=1000, input_tok=4000, cw5=200,
                                     timestamp="2026-01-01T00:01:00+00:00"))
    upsert_prompt(conn, _make_prompt("p-B1", "sess-B",
                                     cache_read=0, input_tok=2000, cw5=500,
                                     timestamp="2026-01-01T00:16:00+00:00"))

    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Tests: GET /cache-economics
# ---------------------------------------------------------------------------

class TestCacheEconomicsRoute:
    def test_route_200(self, tmp_db, client):
        _seed_two_sessions(tmp_db)
        r = client.get("/cache-economics")
        assert r.status_code == 200

    def test_cache_hit_ratio_is_numeric(self, tmp_db, client):
        _seed_two_sessions(tmp_db)
        body = client.get("/cache-economics").json()
        assert isinstance(body["cache_hit_ratio"], float)

    def test_cache_hit_ratio_hand_computed(self, tmp_db, client):
        # cache_read=1000, input=6000 → ratio = 1000/7000 ≈ 0.1429
        _seed_two_sessions(tmp_db)
        body = client.get("/cache-economics").json()
        expected = round(1000 / (6000 + 1000), 4)
        assert abs(body["cache_hit_ratio"] - expected) < 1e-4

    def test_cache_read_tokens_aggregate(self, tmp_db, client):
        _seed_two_sessions(tmp_db)
        body = client.get("/cache-economics").json()
        assert body["cache_read_tokens"] == 1000

    def test_cache_write_5m_aggregate(self, tmp_db, client):
        _seed_two_sessions(tmp_db)
        body = client.get("/cache-economics").json()
        assert body["cache_write_5m_tokens"] == 700  # 200 + 500

    def test_fresh_session_count(self, tmp_db, client):
        # Session B has zero cache reads → fresh_session_count = 1
        _seed_two_sessions(tmp_db)
        body = client.get("/cache-economics").json()
        assert body["fresh_session_count"] == 1

    def test_session_count(self, tmp_db, client):
        _seed_two_sessions(tmp_db)
        body = client.get("/cache-economics").json()
        assert body["session_count"] == 2

    def test_excludes_lifecycle_sessions(self, tmp_db, client):
        # Add a lifecycle session with cache_read — should not count
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        upsert_session(conn, _make_session("lc-sess", start_offset_m=30, is_lifecycle=1))
        upsert_prompt(conn, _make_prompt("p-lc", "lc-sess",
                                         cache_read=9000, input_tok=1000,
                                         timestamp="2026-01-01T00:31:00+00:00"))
        conn.commit()
        conn.close()

        _seed_two_sessions(tmp_db)
        body = client.get("/cache-economics").json()
        # If lifecycle included, ratio would shift significantly
        expected = round(1000 / (6000 + 1000), 4)
        assert abs(body["cache_hit_ratio"] - expected) < 1e-4

    def test_empty_db_returns_zero_ratio(self, tmp_db, client):
        body = client.get("/cache-economics").json()
        assert body["cache_hit_ratio"] == 0.0
        assert body["cache_read_tokens"] == 0

    def test_note_field_present(self, tmp_db, client):
        body = client.get("/cache-economics").json()
        assert "note" in body


# ---------------------------------------------------------------------------
# Tests: GET /runs/{run_id} includes cache_economics
# ---------------------------------------------------------------------------

class TestRunCacheEconomics:
    def _seed_run(self, tmp_db):
        """Seed 2 sessions that form one inferred run, with cache data."""
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        upsert_session(conn, _make_session("r-sess-0", start_offset_m=0))
        upsert_session(conn, _make_session("r-sess-1", start_offset_m=15))
        upsert_prompt(conn, _make_prompt("rp-0", "r-sess-0",
                                         cache_read=500, input_tok=2000,
                                         timestamp="2026-01-01T00:01:00+00:00"))
        upsert_prompt(conn, _make_prompt("rp-1", "r-sess-1",
                                         cache_read=0, input_tok=1000, cw5=300,
                                         timestamp="2026-01-01T00:16:00+00:00"))
        conn.commit()
        conn.close()
        reconstruct_runs()

    def test_run_detail_has_cache_economics(self, tmp_db, client):
        self._seed_run(tmp_db)
        runs = client.get("/runs").json()["runs"]
        run_id = runs[0]["run_id"]
        body = client.get(f"/runs/{run_id}").json()
        assert "cache_economics" in body

    def test_run_cache_hit_ratio_is_numeric(self, tmp_db, client):
        self._seed_run(tmp_db)
        runs = client.get("/runs").json()["runs"]
        run_id = runs[0]["run_id"]
        body = client.get(f"/runs/{run_id}").json()
        ratio = body["cache_economics"]["cache_hit_ratio"]
        assert isinstance(ratio, float)

    def test_run_cache_hit_ratio_hand_computed(self, tmp_db, client):
        # cache_read=500, input=3000 → 500/3500 ≈ 0.1429
        self._seed_run(tmp_db)
        runs = client.get("/runs").json()["runs"]
        run_id = runs[0]["run_id"]
        body = client.get(f"/runs/{run_id}").json()
        expected = round(500 / (3000 + 500), 4)
        assert abs(body["cache_economics"]["cache_hit_ratio"] - expected) < 1e-4


# ---------------------------------------------------------------------------
# Tests: advisor rule_cache_economics
# ---------------------------------------------------------------------------

class TestRuleCacheEconomics:
    def test_low_ratio_returns_recommendation(self):
        from backend.advisor import rule_cache_economics
        rec = rule_cache_economics(
            cache_hit_ratio=0.05,
            fresh_session_count=3,
            fresh_session_overhead_cost=0.02,
        )
        assert rec is not None
        assert rec["type"] == "low_cache_hit_ratio"

    def test_adequate_ratio_returns_none(self):
        from backend.advisor import rule_cache_economics
        rec = rule_cache_economics(
            cache_hit_ratio=0.50,
            fresh_session_count=1,
            fresh_session_overhead_cost=0.001,
        )
        assert rec is None

    def test_boundary_at_0_3(self):
        from backend.advisor import rule_cache_economics
        # Exactly 0.3 → None (adequate)
        assert rule_cache_economics(
            cache_hit_ratio=0.30, fresh_session_count=2, fresh_session_overhead_cost=0.01
        ) is None
        # 0.299 → recommendation
        assert rule_cache_economics(
            cache_hit_ratio=0.299, fresh_session_count=2, fresh_session_overhead_cost=0.01
        ) is not None

    def test_warning_severity_when_overhead_significant(self):
        from backend.advisor import rule_cache_economics
        rec = rule_cache_economics(
            cache_hit_ratio=0.10,
            fresh_session_count=5,
            fresh_session_overhead_cost=0.05,
        )
        assert rec["severity"] == "warning"

    def test_info_severity_when_overhead_minimal(self):
        from backend.advisor import rule_cache_economics
        rec = rule_cache_economics(
            cache_hit_ratio=0.10,
            fresh_session_count=1,
            fresh_session_overhead_cost=0.001,
        )
        assert rec["severity"] == "info"
