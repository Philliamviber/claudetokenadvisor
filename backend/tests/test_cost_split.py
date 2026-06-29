"""
PR4 — FR-003: initial_prompt_share on /prompts/{id}.

Acceptance:
  - /prompts/{id} response includes initial_prompt_share
  - initial_prompt_share.pct_of_session = prompt_cost / session_cost * 100 (hand-computed)
  - initial_prompt_share.flag_optimize_loop = True when pct < 10
  - initial_prompt_share.flag_optimize_loop = False when pct >= 10
  - pct_of_session is None when session has zero cost
"""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

import backend.db as db_module
from backend.db import init_db, upsert_session, upsert_prompt


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_cost_split.db"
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

def _seed(tmp_db, session_cost: float, prompt_cost: float) -> str:
    """Seed one session + one prompt. Returns prompt_uuid."""
    conn = sqlite3.connect(str(tmp_db))
    conn.row_factory = sqlite3.Row

    upsert_session(conn, {
        "session_id":   "sess-a",
        "file_path":    "/tmp/sess-a.jsonl",
        "cwd":          "/repo",
        "git_branch":   "main",
        "start_time":   "2026-01-01T00:00:00+00:00",
        "end_time":     "2026-01-01T00:30:00+00:00",
        "event_count":  5,
        "total_input_tokens":          1000,
        "total_output_tokens":         500,
        "total_cache_read_tokens":     0,
        "total_cache_write_5m_tokens": 0,
        "total_cache_write_1h_tokens": 0,
        "notional_cost": session_cost,
        "is_lifecycle":  0,
    })

    upsert_prompt(conn, {
        "prompt_uuid":                 "prompt-a1",
        "session_id":                  "sess-a",
        "window_id":                   None,
        "timestamp":                   "2026-01-01T00:00:01+00:00",
        "model":                       "claude-sonnet-4-6",
        "total_input_tokens":          200,
        "total_output_tokens":         100,
        "total_cache_read_tokens":     0,
        "total_cache_write_5m_tokens": 0,
        "total_cache_write_1h_tokens": 0,
        "subagent_input_tokens":       0,
        "subagent_output_tokens":      0,
        "notional_cost":               prompt_cost,
        "user_text":                   "hello",
    })

    conn.commit()
    conn.close()
    return "prompt-a1"


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestInitialPromptShare:
    def test_block_present(self, tmp_db, client):
        _seed(tmp_db, session_cost=1.0, prompt_cost=0.05)
        body = client.get("/prompts/prompt-a1").json()
        assert "initial_prompt_share" in body

    def test_pct_hand_computed(self, tmp_db, client):
        # prompt_cost=0.05, session_cost=1.0 → pct=5.0
        _seed(tmp_db, session_cost=1.0, prompt_cost=0.05)
        share = client.get("/prompts/prompt-a1").json()["initial_prompt_share"]
        assert abs(share["pct_of_session"] - 5.0) < 0.01

    def test_flag_optimize_loop_true_under_10pct(self, tmp_db, client):
        # 5% < 10% → flag_optimize_loop = True
        _seed(tmp_db, session_cost=1.0, prompt_cost=0.05)
        share = client.get("/prompts/prompt-a1").json()["initial_prompt_share"]
        assert share["flag_optimize_loop"] is True

    def test_flag_optimize_loop_false_at_or_above_10pct(self, tmp_db, client):
        # 50% >= 10% → flag_optimize_loop = False
        _seed(tmp_db, session_cost=1.0, prompt_cost=0.50)
        share = client.get("/prompts/prompt-a1").json()["initial_prompt_share"]
        assert share["flag_optimize_loop"] is False

    def test_pct_none_when_session_cost_zero(self, tmp_db, client):
        # session_cost=0 → pct_of_session=None, flag_optimize_loop=False
        _seed(tmp_db, session_cost=0.0, prompt_cost=0.05)
        share = client.get("/prompts/prompt-a1").json()["initial_prompt_share"]
        assert share["pct_of_session"] is None
        assert share["flag_optimize_loop"] is False

    def test_prompt_and_session_costs_present(self, tmp_db, client):
        _seed(tmp_db, session_cost=2.0, prompt_cost=0.10)
        share = client.get("/prompts/prompt-a1").json()["initial_prompt_share"]
        assert abs(share["prompt_notional_cost"] - 0.10) < 1e-6
        assert abs(share["session_notional_cost"] - 2.0) < 1e-6

    def test_boundary_exactly_10pct(self, tmp_db, client):
        # pct = 10.0 → flag_optimize_loop = False (not strictly < 10)
        _seed(tmp_db, session_cost=1.0, prompt_cost=0.10)
        share = client.get("/prompts/prompt-a1").json()["initial_prompt_share"]
        assert abs(share["pct_of_session"] - 10.0) < 0.01
        assert share["flag_optimize_loop"] is False
