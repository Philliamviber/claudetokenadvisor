"""
PR13 — API usage reconciliation tests.

Acceptance:
  - insert_api_usage logs a row after a (mocked) review call.
  - GET /api/usage returns over_time / by_model / totals from real data.
  - GET /api/cost-estimate?window_days=30 returns daily/weekly/monthly USD.
  - ?review=true without a key → ai_narrative is null, numbers still present.
"""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import backend.config
import backend.db as db_module
from backend.db import init_db, get_conn, insert_api_usage, upsert_session


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_api_usage.db"
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    monkeypatch.setattr(backend.config, "DB_PATH", db_path)
    init_db()
    yield db_path


@pytest.fixture()
def client(tmp_db):
    from backend.api import app  # noqa: PLC0415

    @asynccontextmanager
    async def noop_lifespan(a):
        yield

    app.router.lifespan_context = noop_lifespan
    return TestClient(app, raise_server_exceptions=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_session(conn, session_id="sess-1", cost=0.10, tokens=1000):
    now = datetime.now(timezone.utc)
    upsert_session(conn, {
        "session_id": session_id,
        "file_path": f"/tmp/{session_id}.jsonl",
        "cwd": "/repo/myproject",
        "git_branch": "main",
        "start_time": (now - timedelta(days=1)).isoformat(),
        "end_time": now.isoformat(),
        "event_count": 5,
        "total_input_tokens": tokens // 2,
        "total_output_tokens": tokens // 2,
        "total_cache_read_tokens": 0,
        "total_cache_write_5m_tokens": 0,
        "total_cache_write_1h_tokens": 0,
        "notional_cost": cost,
        "is_lifecycle": 0,
    })


# ---------------------------------------------------------------------------
# Unit tests: insert_api_usage
# ---------------------------------------------------------------------------

def test_insert_api_usage_stores_row(tmp_db):
    conn = get_conn()
    try:
        row_id = insert_api_usage(
            conn,
            model="claude-sonnet-4-6",
            input_tokens=500,
            output_tokens=200,
            cache_read_tokens=50,
            cache_creation_tokens=0,
            cost_usd=0.0023,
            source="review",
        )
        conn.commit()
        assert row_id is not None
        row = conn.execute("SELECT * FROM api_usage WHERE id = ?", (row_id,)).fetchone()
        assert row is not None
        assert row["model"] == "claude-sonnet-4-6"
        assert row["input_tokens"] == 500
        assert row["output_tokens"] == 200
        assert row["cache_read_tokens"] == 50
        assert row["cost_usd"] == pytest.approx(0.0023)
        assert row["source"] == "review"
    finally:
        conn.close()


def test_insert_api_usage_null_cost_allowed(tmp_db):
    conn = get_conn()
    try:
        row_id = insert_api_usage(
            conn,
            model="unknown-model-x",
            input_tokens=100,
            output_tokens=50,
            cost_usd=None,
        )
        conn.commit()
        row = conn.execute("SELECT cost_usd FROM api_usage WHERE id = ?", (row_id,)).fetchone()
        assert row["cost_usd"] is None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Integration tests: reviewer logging (mocked)
# ---------------------------------------------------------------------------

def test_reviewer_logs_api_usage_on_success(tmp_db, monkeypatch):
    """After run_review, an api_usage row should be inserted."""
    mock_usage = MagicMock()
    mock_usage.input_tokens = 400
    mock_usage.output_tokens = 150
    mock_usage.cache_read_input_tokens = 20
    mock_usage.cache_creation_input_tokens = 0

    mock_content = MagicMock()
    mock_content.text = '{"score": 7, "verdict": "ok", "cost_efficiency": "fine", "issues": [], "rewrite_suggestions": [], "claude_code_tips": [], "syntax_hints": []}'

    mock_response = MagicMock()
    mock_response.content = [mock_content]
    mock_response.usage = mock_usage

    mock_client = MagicMock()
    mock_client.messages.create.return_value = mock_response

    import backend.reviewer as reviewer_mod  # noqa: PLC0415
    with patch.object(reviewer_mod, "_get_client", return_value=mock_client):
        result, err = reviewer_mod.run_review(
            prompt_uuid="uuid-test-1",
            prompt_text="Please refactor this function.",
            review_model="claude-sonnet-4-6",
        )

    assert err is None
    assert result is not None

    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM api_usage WHERE source = 'review'").fetchall()
        assert len(rows) == 1
        r = rows[0]
        assert r["model"] == "claude-sonnet-4-6"
        assert r["input_tokens"] == 400
        assert r["output_tokens"] == 150
        assert r["cache_read_tokens"] == 20
        assert r["cost_usd"] is not None  # compute_turn_cost should return a value
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Integration tests: GET /api/usage
# ---------------------------------------------------------------------------

def test_get_api_usage_empty(client):
    resp = client.get("/api/usage")
    assert resp.status_code == 200
    data = resp.json()
    assert "over_time" in data
    assert "by_model" in data
    assert "totals" in data
    assert data["totals"]["calls"] == 0
    assert data["totals"]["total_cost_usd"] == 0.0


def test_get_api_usage_with_data(tmp_db, client):
    conn = get_conn()
    try:
        insert_api_usage(conn, model="claude-sonnet-4-6", input_tokens=100, output_tokens=50, cost_usd=0.001)
        insert_api_usage(conn, model="claude-sonnet-4-6", input_tokens=200, output_tokens=80, cost_usd=0.002)
        insert_api_usage(conn, model="claude-haiku-4-5", input_tokens=50, output_tokens=20, cost_usd=0.0005)
        conn.commit()
    finally:
        conn.close()

    resp = client.get("/api/usage")
    assert resp.status_code == 200
    data = resp.json()

    assert data["totals"]["calls"] == 3
    assert data["totals"]["total_cost_usd"] == pytest.approx(0.0035, abs=1e-6)

    models = {r["model"] for r in data["by_model"]}
    assert "claude-sonnet-4-6" in models
    assert "claude-haiku-4-5" in models

    assert len(data["over_time"]) >= 1


# ---------------------------------------------------------------------------
# Integration tests: GET /api/cost-estimate
# ---------------------------------------------------------------------------

def test_cost_estimate_no_data(client):
    resp = client.get("/api/cost-estimate", params={"window_days": 30})
    assert resp.status_code == 200
    data = resp.json()
    assert "basis" in data
    assert "projection" in data
    assert "by_model" in data
    assert "by_workspace" in data
    assert data["basis"]["total_cost_usd"] == 0.0
    assert data["projection"]["daily_usd"] == 0.0
    assert data["projection"]["weekly_usd"] == 0.0
    assert data["projection"]["monthly_usd"] == 0.0


def test_cost_estimate_numeric_projection(tmp_db, client):
    """Numeric projections are present; ai_narrative is null when no API key."""
    conn = get_conn()
    try:
        _make_session(conn, "sess-1", cost=0.10, tokens=1000)
        conn.commit()
    finally:
        conn.close()

    # No API key configured → ai_narrative must be null; numbers must be present
    import backend.reviewer as reviewer_mod  # noqa: PLC0415
    with patch.object(reviewer_mod, "_get_client", side_effect=ValueError("no key")):
        resp = client.get("/api/cost-estimate", params={"window_days": 30, "review": "true"})

    assert resp.status_code == 200
    data = resp.json()
    assert data["ai_narrative"] is None, "ai_narrative must be null when API key absent"
    assert "basis" in data
    assert "projection" in data
    assert isinstance(data["projection"]["daily_usd"], float)
    assert isinstance(data["projection"]["weekly_usd"], float)
    assert isinstance(data["projection"]["monthly_usd"], float)
    # weekly ≈ 7 × daily
    assert data["projection"]["weekly_usd"] == pytest.approx(
        data["projection"]["daily_usd"] * 7, rel=1e-5
    )
    # monthly ≈ 30 × daily
    assert data["projection"]["monthly_usd"] == pytest.approx(
        data["projection"]["daily_usd"] * 30, rel=1e-5
    )


def test_cost_estimate_window_days_param(client):
    resp = client.get("/api/cost-estimate", params={"window_days": 7})
    assert resp.status_code == 200
    data = resp.json()
    assert data["basis"]["window_days"] == 7
