"""
Tests for PR15: agent ROI cost ranking (C6) + model recommendation history (C9).

Acceptance:
- Agents ranked by cost (ROI column shows None + deferred note).
- Per-task recommended/actual table + aggregate; mismatch flag and advice work correctly.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from backend.agents import (
    get_agent_ranking,
    get_agent_ranking_aggregate,
    _agent_label,
)
from backend.model_rec import (
    TASK_MODEL_RECOMMENDATIONS,
    check_model_mismatch,
    get_model_recommendations_by_task,
    get_model_recommendations_aggregate,
)

# ---------------------------------------------------------------------------
# Shared schema + helpers
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid                     TEXT NOT NULL UNIQUE,
    session_id               TEXT NOT NULL,
    file_path                TEXT DEFAULT '',
    timestamp                TEXT NOT NULL,
    event_type               TEXT NOT NULL DEFAULT 'assistant',
    model                    TEXT,
    is_sidechain             INTEGER NOT NULL DEFAULT 0,
    git_branch               TEXT,
    notional_cost            REAL,
    input_tokens             INTEGER DEFAULT 0,
    output_tokens            INTEGER DEFAULT 0,
    cache_read_input_tokens  INTEGER DEFAULT 0,
    cache_write_5m_tokens    INTEGER DEFAULT 0,
    cache_write_1h_tokens    INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS prompts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_uuid TEXT NOT NULL UNIQUE,
    session_id  TEXT NOT NULL,
    timestamp   TEXT NOT NULL,
    user_text   TEXT
);
CREATE TABLE IF NOT EXISTS task_type_overrides (
    session_id  TEXT PRIMARY KEY,
    task_type   TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS artifacts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    event_uuid    TEXT NOT NULL,
    session_id    TEXT NOT NULL,
    tool_use_id   TEXT NOT NULL UNIQUE,
    artifact_type TEXT NOT NULL,
    file_path     TEXT NOT NULL,
    timestamp     TEXT NOT NULL
);
"""


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    conn.commit()
    return conn


def _now_minus(hours: int = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def _insert_event(
    conn, uuid, session_id, timestamp,
    notional_cost=0.0,
    is_sidechain=0,
    event_type="assistant",
    model=None,
    git_branch=None,
    file_path="",
    input_tokens=0,
    output_tokens=0,
):
    conn.execute(
        """INSERT INTO events
           (uuid, session_id, file_path, timestamp, event_type, model,
            is_sidechain, git_branch, notional_cost, input_tokens, output_tokens)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (uuid, session_id, file_path, timestamp, event_type, model,
         is_sidechain, git_branch, notional_cost, input_tokens, output_tokens),
    )


def _insert_prompt(conn, prompt_uuid, session_id, timestamp, user_text=None):
    conn.execute(
        "INSERT INTO prompts (prompt_uuid, session_id, timestamp, user_text) VALUES (?, ?, ?, ?)",
        (prompt_uuid, session_id, timestamp, user_text),
    )


def _insert_override(conn, session_id, task_type):
    conn.execute(
        "INSERT OR REPLACE INTO task_type_overrides (session_id, task_type, updated_at) VALUES (?, ?, ?)",
        (session_id, task_type, _now_minus()),
    )


# ===========================================================================
# Tests: backend/agents.py — agent ROI ranking (C6 cost side)
# ===========================================================================

class TestAgentLabel:
    def test_agent_number_extracted(self):
        assert _agent_label("/path/to/agent-3.jsonl") == "Agent 3"
        assert _agent_label("/some/agent-10.jsonl") == "Agent 10"

    def test_case_insensitive(self):
        assert _agent_label("/path/Agent-5.jsonl") == "Agent 5"

    def test_no_match_returns_subagent(self):
        assert _agent_label("/some/main.jsonl") == "Subagent"
        assert _agent_label(None) == "Subagent"
        assert _agent_label("") == "Subagent"


class TestGetAgentRanking:
    def test_no_sidechain_events_returns_empty(self):
        conn = _make_conn()
        assert get_agent_ranking(conn, days=7) == []

    def test_non_sidechain_events_excluded(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=5.0, is_sidechain=0)
        conn.commit()
        assert get_agent_ranking(conn, days=7) == []

    def test_single_agent_ranked_first(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "sub1", ts, notional_cost=2.0, is_sidechain=1,
                      file_path="/path/agent-1.jsonl")
        conn.commit()
        ranking = get_agent_ranking(conn, days=7)
        assert len(ranking) == 1
        row = ranking[0]
        assert row["rank"] == 1
        assert row["session_id"] == "sub1"
        assert row["total_cost"] == pytest.approx(2.0, abs=1e-6)
        assert row["roi"] == 0.0  # cost > 0 but no file changes → 0
        assert "no file changes" in row["roi_note"]
        assert row["label"] == "Agent 1"

    def test_multiple_agents_sorted_cost_desc(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "sub1", ts, notional_cost=1.0, is_sidechain=1,
                      file_path="/path/agent-1.jsonl")
        _insert_event(conn, "e2", "sub2", ts, notional_cost=5.0, is_sidechain=1,
                      file_path="/path/agent-2.jsonl")
        _insert_event(conn, "e3", "sub3", ts, notional_cost=2.0, is_sidechain=1,
                      file_path="/path/agent-3.jsonl")
        conn.commit()
        ranking = get_agent_ranking(conn, days=7)
        assert len(ranking) == 3
        assert ranking[0]["session_id"] == "sub2"
        assert ranking[0]["rank"] == 1
        assert ranking[1]["session_id"] == "sub3"
        assert ranking[1]["rank"] == 2
        assert ranking[2]["session_id"] == "sub1"
        assert ranking[2]["rank"] == 3

    def test_multiple_turns_per_agent_aggregated(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "sub1", ts, notional_cost=1.0, is_sidechain=1,
                      input_tokens=100, output_tokens=50)
        _insert_event(conn, "e2", "sub1", ts, notional_cost=2.0, is_sidechain=1,
                      input_tokens=200, output_tokens=100)
        conn.commit()
        ranking = get_agent_ranking(conn, days=7)
        assert len(ranking) == 1
        assert ranking[0]["total_cost"] == pytest.approx(3.0, abs=1e-6)
        assert ranking[0]["turn_count"] == 2
        assert ranking[0]["input_tokens"] == 300
        assert ranking[0]["output_tokens"] == 150

    def test_old_events_excluded(self):
        conn = _make_conn()
        _insert_event(conn, "e1", "sub1", _now_minus(1), notional_cost=2.0, is_sidechain=1)
        _insert_event(conn, "e2", "sub2", _now_minus(24 * 10), notional_cost=99.0, is_sidechain=1)
        conn.commit()
        ranking = get_agent_ranking(conn, days=7)
        assert len(ranking) == 1
        assert ranking[0]["session_id"] == "sub1"

    def test_user_events_excluded(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "sub1", ts, notional_cost=5.0, is_sidechain=1,
                      event_type="user")
        conn.commit()
        assert get_agent_ranking(conn, days=7) == []

    def test_roi_fields_present_on_all_rows(self):
        conn = _make_conn()
        ts = _now_minus(1)
        for i in range(3):
            _insert_event(conn, f"e{i}", f"sub{i}", ts, notional_cost=float(i + 1),
                          is_sidechain=1)
        conn.commit()
        for row in get_agent_ranking(conn, days=7):
            assert "roi" in row
            assert row["roi"] == 0.0  # no file changes → roi=0
            assert "roi_note" in row
            assert "no file changes" in row["roi_note"]


class TestGetAgentRankingAggregate:
    def test_empty_returns_zeroes(self):
        conn = _make_conn()
        agg = get_agent_ranking_aggregate(conn, days=7)
        assert agg["agent_count"] == 0
        assert agg["total_cost"] == 0.0
        assert agg["total_tokens"] == 0
        assert agg["total_turns"] == 0

    def test_counts_distinct_sessions(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "sub1", ts, notional_cost=1.0, is_sidechain=1)
        _insert_event(conn, "e2", "sub1", ts, notional_cost=2.0, is_sidechain=1)
        _insert_event(conn, "e3", "sub2", ts, notional_cost=3.0, is_sidechain=1)
        conn.commit()
        agg = get_agent_ranking_aggregate(conn, days=7)
        assert agg["agent_count"] == 2
        assert agg["total_cost"] == pytest.approx(6.0, abs=1e-6)
        assert agg["total_turns"] == 3

    def test_non_sidechain_excluded_from_aggregate(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "main", ts, notional_cost=100.0, is_sidechain=0)
        _insert_event(conn, "e2", "sub1", ts, notional_cost=5.0, is_sidechain=1)
        conn.commit()
        agg = get_agent_ranking_aggregate(conn, days=7)
        assert agg["agent_count"] == 1
        assert agg["total_cost"] == pytest.approx(5.0, abs=1e-6)


# ===========================================================================
# Tests: backend/model_rec.py — model recommendation history (C9)
# ===========================================================================

class TestCheckModelMismatch:
    def test_haiku_for_testing_no_mismatch(self):
        assert check_model_mismatch("claude-haiku-4-5", "testing") is False

    def test_sonnet_for_testing_is_mismatch(self):
        assert check_model_mismatch("claude-sonnet-4-6", "testing") is True

    def test_opus_for_testing_is_mismatch(self):
        assert check_model_mismatch("claude-opus-4-8", "testing") is True

    def test_haiku_for_implementation_is_not_mismatch(self):
        # Haiku is cheaper than recommended sonnet — not a mismatch (underspend is fine)
        assert check_model_mismatch("claude-haiku-4-5", "implementation") is False

    def test_sonnet_for_implementation_no_mismatch(self):
        assert check_model_mismatch("claude-sonnet-4-6", "implementation") is False

    def test_opus_for_implementation_is_mismatch(self):
        assert check_model_mismatch("claude-opus-4-8", "implementation") is True

    def test_unknown_task_type_no_mismatch(self):
        assert check_model_mismatch("claude-opus-4-8", "unknown") is False

    def test_none_model_no_mismatch(self):
        assert check_model_mismatch(None, "testing") is False

    def test_unknown_model_no_mismatch(self):
        assert check_model_mismatch("gpt-99-turbo", "testing") is False

    def test_haiku_dated_alias_no_mismatch_for_documentation(self):
        assert check_model_mismatch("claude-haiku-4-5-20251001", "documentation") is False

    def test_fable_for_automation_is_mismatch(self):
        assert check_model_mismatch("claude-fable-5", "automation") is True


class TestTaskModelRecommendations:
    def test_all_task_types_have_recommendation_entry(self):
        from backend.classify import TASK_TYPES
        for task_type in TASK_TYPES:
            assert task_type in TASK_MODEL_RECOMMENDATIONS, (
                f"task_type={task_type!r} missing from TASK_MODEL_RECOMMENDATIONS"
            )

    def test_unknown_maps_to_none(self):
        assert TASK_MODEL_RECOMMENDATIONS["unknown"] is None

    def test_haiku_recommended_for_mechanical_tasks(self):
        for t in ("testing", "documentation", "release", "automation"):
            assert TASK_MODEL_RECOMMENDATIONS[t] == "claude-haiku-4-5", (
                f"{t} should recommend haiku"
            )

    def test_sonnet_recommended_for_reasoning_tasks(self):
        for t in ("implementation", "debugging", "code_review", "security_review", "planning"):
            assert TASK_MODEL_RECOMMENDATIONS[t] == "claude-sonnet-4-6", (
                f"{t} should recommend sonnet"
            )


class TestGetModelRecommendationsByTask:
    def test_no_events_returns_empty(self):
        conn = _make_conn()
        assert get_model_recommendations_by_task(conn, days=7) == []

    def test_single_task_no_mismatch(self):
        conn = _make_conn()
        ts = _now_minus(1)
        # implementation task, sonnet (no mismatch)
        _insert_event(conn, "e1", "s1", ts, notional_cost=2.0,
                      model="claude-sonnet-4-6", git_branch="feat/auth")
        conn.commit()
        rows = get_model_recommendations_by_task(conn, days=7)
        assert len(rows) == 1
        r = rows[0]
        assert r["task_type"] == "implementation"
        assert r["recommended_model"] == "claude-sonnet-4-6"
        assert r["has_mismatch"] is False
        assert r["advice"] is None

    def test_mismatch_detected_for_mechanical_task(self):
        conn = _make_conn()
        ts = _now_minus(1)
        # documentation with opus — should flag mismatch
        _insert_event(conn, "e1", "s1", ts, notional_cost=5.0,
                      model="claude-opus-4-8", git_branch="docs/guide")
        conn.commit()
        rows = get_model_recommendations_by_task(conn, days=7)
        doc_row = next(r for r in rows if r["task_type"] == "documentation")
        assert doc_row["has_mismatch"] is True
        assert doc_row["advice"] is not None
        assert "haiku" in doc_row["advice"].lower()

    def test_sorted_by_cost_desc(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=10.0,
                      model="claude-sonnet-4-6", git_branch="feat/big")
        _insert_event(conn, "e2", "s2", ts, notional_cost=1.0,
                      model="claude-haiku-4-5", git_branch="docs/readme")
        conn.commit()
        rows = get_model_recommendations_by_task(conn, days=7)
        assert rows[0]["total_cost"] >= rows[1]["total_cost"]

    def test_session_count_is_distinct_sessions(self):
        conn = _make_conn()
        ts = _now_minus(1)
        # Two sessions on feat/ branch
        _insert_event(conn, "e1", "s1", ts, notional_cost=1.0,
                      model="claude-sonnet-4-6", git_branch="feat/a")
        _insert_event(conn, "e2", "s2", ts, notional_cost=2.0,
                      model="claude-sonnet-4-6", git_branch="feat/b")
        conn.commit()
        rows = get_model_recommendations_by_task(conn, days=7)
        impl = next(r for r in rows if r["task_type"] == "implementation")
        assert impl["session_count"] == 2

    def test_override_wins_over_branch(self):
        conn = _make_conn()
        ts = _now_minus(1)
        # feat/ branch → implementation, but override → testing
        _insert_event(conn, "e1", "s1", ts, notional_cost=5.0,
                      model="claude-sonnet-4-6", git_branch="feat/auth")
        _insert_override(conn, "s1", "testing")
        conn.commit()
        rows = get_model_recommendations_by_task(conn, days=7)
        task_map = {r["task_type"]: r for r in rows}
        # With override → testing + sonnet = mismatch
        assert "testing" in task_map
        assert task_map["testing"]["has_mismatch"] is True
        assert "implementation" not in task_map

    def test_actual_models_list_sorted_cost_desc(self):
        conn = _make_conn()
        ts = _now_minus(1)
        # Same task type (docs/) but two sessions with different models
        _insert_event(conn, "e1", "s1", ts, notional_cost=0.5,
                      model="claude-haiku-4-5", git_branch="docs/readme")
        _insert_event(conn, "e2", "s2", ts, notional_cost=3.0,
                      model="claude-sonnet-4-6", git_branch="docs/guide")
        conn.commit()
        rows = get_model_recommendations_by_task(conn, days=7)
        doc = next(r for r in rows if r["task_type"] == "documentation")
        models = doc["actual_models"]
        assert len(models) == 2
        assert models[0]["total_cost"] >= models[1]["total_cost"]

    def test_old_events_excluded(self):
        conn = _make_conn()
        _insert_event(conn, "e1", "s1", _now_minus(1), notional_cost=2.0,
                      model="claude-sonnet-4-6", git_branch="feat/auth")
        _insert_event(conn, "e2", "s2", _now_minus(24 * 10), notional_cost=99.0,
                      model="claude-opus-4-8", git_branch="feat/old")
        conn.commit()
        rows = get_model_recommendations_by_task(conn, days=7)
        # Only one session in window
        assert sum(r["session_count"] for r in rows) == 1

    def test_events_with_null_model_excluded(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=2.0,
                      model=None, git_branch="feat/auth")
        conn.commit()
        rows = get_model_recommendations_by_task(conn, days=7)
        assert rows == []

    def test_unknown_task_type_has_no_recommendation(self):
        conn = _make_conn()
        ts = _now_minus(1)
        # main branch → unknown task type
        _insert_event(conn, "e1", "s1", ts, notional_cost=2.0,
                      model="claude-opus-4-8", git_branch="main")
        conn.commit()
        rows = get_model_recommendations_by_task(conn, days=7)
        unknown = next((r for r in rows if r["task_type"] == "unknown"), None)
        if unknown:
            assert unknown["recommended_model"] is None
            assert unknown["has_mismatch"] is False


class TestGetModelRecommendationsAggregate:
    def test_empty_returns_zeroes(self):
        conn = _make_conn()
        agg = get_model_recommendations_aggregate(conn, days=7)
        assert agg["task_types_seen"] == 0
        assert agg["task_types_with_mismatch"] == 0
        assert agg["mismatch_rate"] == 0.0

    def test_mismatch_rate_computed(self):
        conn = _make_conn()
        ts = _now_minus(1)
        # implementation with sonnet — no mismatch
        _insert_event(conn, "e1", "s1", ts, notional_cost=1.0,
                      model="claude-sonnet-4-6", git_branch="feat/auth")
        # testing with opus — mismatch
        _insert_event(conn, "e2", "s2", ts, notional_cost=2.0,
                      model="claude-opus-4-8", git_branch="test/cov")
        conn.commit()
        agg = get_model_recommendations_aggregate(conn, days=7)
        assert agg["task_types_seen"] == 2
        assert agg["task_types_with_mismatch"] == 1
        assert agg["mismatch_rate"] == pytest.approx(0.5, abs=0.001)


# ---------------------------------------------------------------------------
# Smoke tests: ensure modules import no network libraries
# ---------------------------------------------------------------------------

class TestNoNetworkImports:
    def test_agents_no_network_libs(self):
        import pathlib
        import backend.agents as mod
        source = pathlib.Path(mod.__file__).read_text(encoding="utf-8")
        for lib in ("anthropic", "requests", "httpx", "urllib3", "aiohttp"):
            assert lib not in source

    def test_model_rec_no_network_libs(self):
        import pathlib
        import backend.model_rec as mod
        source = pathlib.Path(mod.__file__).read_text(encoding="utf-8")
        for lib in ("anthropic", "requests", "httpx", "urllib3", "aiohttp"):
            assert lib not in source
