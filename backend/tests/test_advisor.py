"""
Tests for PR7: recommendations table + advisor rules engine core.

Acceptance:
- Rules are pure, unit-tested functions; recommendations persist to the table.
- The module makes zero network calls (asserted).
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from backend.advisor import (
    acknowledge_recommendation,
    evaluate_session,
    get_recommendations,
    rule_context_threshold,
    rule_high_cost_session,
    rule_high_subagent_fanout,
    save_recommendation,
)


# ---------------------------------------------------------------------------
# Zero-network-call assertion
# ---------------------------------------------------------------------------

class TestNoNetworkCalls:
    def test_advisor_imports_no_network_libraries(self):
        """advisor.py source must not reference any network/HTTP library."""
        import backend.advisor as advisor_mod
        source = Path(advisor_mod.__file__).read_text(encoding="utf-8")
        network_libs = [
            "anthropic", "requests", "httpx", "urllib3",
            "aiohttp", "http.client",
        ]
        for lib in network_libs:
            assert lib not in source, (
                f"advisor.py must not import {lib!r} — no network calls allowed"
            )


# ---------------------------------------------------------------------------
# rule_context_threshold — pure function
# ---------------------------------------------------------------------------

class TestRuleContextThreshold:
    def test_below_50k_returns_none(self):
        assert rule_context_threshold(49_999) is None

    def test_zero_returns_none(self):
        assert rule_context_threshold(0) is None

    def test_at_50k_returns_info(self):
        rec = rule_context_threshold(50_000)
        assert rec is not None
        assert rec["severity"] == "info"
        assert rec["type"] == "context_growing"

    def test_at_100k_returns_info(self):
        rec = rule_context_threshold(100_000)
        assert rec is not None
        assert rec["severity"] == "info"
        assert rec["type"] == "context_large"

    def test_between_50k_and_100k_returns_context_growing(self):
        rec = rule_context_threshold(75_000)
        assert rec is not None
        assert rec["type"] == "context_growing"

    def test_at_150k_returns_warning(self):
        rec = rule_context_threshold(150_000)
        assert rec is not None
        assert rec["severity"] == "warning"
        assert rec["type"] == "context_approaching_limit"

    def test_at_180k_returns_critical(self):
        rec = rule_context_threshold(180_000)
        assert rec is not None
        assert rec["severity"] == "critical"
        assert rec["type"] == "context_too_large"

    def test_above_180k_still_critical(self):
        rec = rule_context_threshold(250_000)
        assert rec is not None
        assert rec["severity"] == "critical"

    def test_highest_threshold_wins_at_185k(self):
        """185k should return critical, not warning."""
        rec = rule_context_threshold(185_000)
        assert rec is not None
        assert rec["severity"] == "critical"

    def test_session_id_propagates(self):
        rec = rule_context_threshold(160_000, session_id="sess-abc")
        assert rec is not None
        assert rec["session_id"] == "sess-abc"

    def test_no_session_id_is_none(self):
        rec = rule_context_threshold(160_000)
        assert rec is not None
        assert rec["session_id"] is None

    def test_evidence_is_valid_json_with_expected_keys(self):
        rec = rule_context_threshold(160_000)
        assert rec is not None
        ev = json.loads(rec["evidence"])
        assert "context_tokens" in ev
        assert "threshold" in ev
        assert ev["context_tokens"] == 160_000
        assert ev["threshold"] == 150_000

    def test_evidence_at_180k_has_correct_threshold(self):
        rec = rule_context_threshold(185_000)
        assert rec is not None
        ev = json.loads(rec["evidence"])
        assert ev["threshold"] == 180_000

    def test_required_keys_present(self):
        rec = rule_context_threshold(160_000)
        assert rec is not None
        for key in ("severity", "type", "message", "reason", "evidence",
                    "suggested_action", "estimated_benefit"):
            assert key in rec, f"Missing key: {key}"


# ---------------------------------------------------------------------------
# rule_high_cost_session — pure function
# ---------------------------------------------------------------------------

class TestRuleHighCostSession:
    def test_below_threshold_returns_none(self):
        assert rule_high_cost_session(1.99) is None

    def test_zero_cost_returns_none(self):
        assert rule_high_cost_session(0.0) is None

    def test_at_threshold_returns_warning(self):
        rec = rule_high_cost_session(2.00)
        assert rec is not None
        assert rec["severity"] == "warning"
        assert rec["type"] == "high_session_cost"

    def test_above_threshold_returns_warning(self):
        rec = rule_high_cost_session(10.00)
        assert rec is not None
        assert rec["severity"] == "warning"

    def test_custom_threshold(self):
        assert rule_high_cost_session(0.50, threshold_dollars=1.0) is None
        rec = rule_high_cost_session(1.50, threshold_dollars=1.0)
        assert rec is not None
        assert rec["severity"] == "warning"

    def test_session_id_propagates(self):
        rec = rule_high_cost_session(5.00, session_id="sess-cost")
        assert rec is not None
        assert rec["session_id"] == "sess-cost"

    def test_evidence_contains_cost_and_threshold(self):
        rec = rule_high_cost_session(5.00)
        assert rec is not None
        ev = json.loads(rec["evidence"])
        assert ev["session_cost"] == 5.00
        assert ev["threshold"] == 2.0

    def test_required_keys_present(self):
        rec = rule_high_cost_session(3.00)
        assert rec is not None
        for key in ("severity", "type", "message", "reason", "evidence",
                    "suggested_action", "estimated_benefit"):
            assert key in rec, f"Missing key: {key}"


# ---------------------------------------------------------------------------
# rule_high_subagent_fanout — pure function
# ---------------------------------------------------------------------------

class TestRuleHighSubagentFanout:
    def test_below_threshold_returns_none(self):
        assert rule_high_subagent_fanout(5) is None

    def test_zero_returns_none(self):
        assert rule_high_subagent_fanout(0) is None

    def test_at_threshold_returns_warning(self):
        rec = rule_high_subagent_fanout(6)
        assert rec is not None
        assert rec["severity"] == "warning"
        assert rec["type"] == "high_subagent_fanout"

    def test_above_threshold_returns_warning(self):
        rec = rule_high_subagent_fanout(10)
        assert rec is not None
        assert rec["severity"] == "warning"

    def test_custom_threshold(self):
        assert rule_high_subagent_fanout(3, threshold=4) is None
        rec = rule_high_subagent_fanout(4, threshold=4)
        assert rec is not None

    def test_session_id_propagates(self):
        rec = rule_high_subagent_fanout(8, session_id="sess-fan")
        assert rec is not None
        assert rec["session_id"] == "sess-fan"

    def test_evidence_contains_fanout_and_threshold(self):
        rec = rule_high_subagent_fanout(8)
        assert rec is not None
        ev = json.loads(rec["evidence"])
        assert ev["fanout"] == 8
        assert ev["threshold"] == 6

    def test_required_keys_present(self):
        rec = rule_high_subagent_fanout(7)
        assert rec is not None
        for key in ("severity", "type", "message", "reason", "evidence",
                    "suggested_action", "estimated_benefit"):
            assert key in rec, f"Missing key: {key}"


# ---------------------------------------------------------------------------
# evaluate_session — orchestrates all rules
# ---------------------------------------------------------------------------

class TestEvaluateSession:
    def test_clean_session_returns_empty(self):
        recs = evaluate_session(
            session_id="s1",
            peak_context_tokens=10_000,
            session_cost=0.10,
            max_subagent_fanout=1,
        )
        assert recs == []

    def test_high_context_fires_one_rec(self):
        recs = evaluate_session(
            session_id="s2",
            peak_context_tokens=160_000,
        )
        assert len(recs) == 1
        assert recs[0]["severity"] == "warning"
        assert recs[0]["type"] == "context_approaching_limit"

    def test_critical_context_fires_one_rec(self):
        recs = evaluate_session(
            session_id="s3",
            peak_context_tokens=185_000,
        )
        assert len(recs) == 1
        assert recs[0]["severity"] == "critical"

    def test_multiple_rules_all_fire(self):
        recs = evaluate_session(
            session_id="s4",
            peak_context_tokens=185_000,
            session_cost=5.00,
            max_subagent_fanout=8,
        )
        assert len(recs) == 3
        types = {r["type"] for r in recs}
        assert "context_too_large" in types
        assert "high_session_cost" in types
        assert "high_subagent_fanout" in types

    def test_none_inputs_produce_no_recs(self):
        recs = evaluate_session()
        assert recs == []

    def test_only_cost_input(self):
        recs = evaluate_session(session_cost=3.00)
        assert len(recs) == 1
        assert recs[0]["type"] == "high_session_cost"

    def test_session_id_present_on_all_recs(self):
        recs = evaluate_session(
            session_id="sess-x",
            peak_context_tokens=185_000,
            session_cost=5.00,
            max_subagent_fanout=8,
        )
        for rec in recs:
            assert rec["session_id"] == "sess-x"


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def mem_conn():
    """In-memory SQLite connection with recommendations table."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE recommendations (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id        TEXT,
            created_at        TEXT NOT NULL,
            severity          TEXT NOT NULL,
            type              TEXT NOT NULL,
            message           TEXT NOT NULL,
            reason            TEXT,
            evidence          TEXT,
            suggested_action  TEXT,
            estimated_benefit TEXT,
            acknowledged      INTEGER NOT NULL DEFAULT 0
        );
    """)
    return conn


class TestPersistence:
    def test_save_returns_positive_int_id(self, mem_conn):
        rec = rule_context_threshold(160_000, session_id="sess-1")
        row_id = save_recommendation(mem_conn, rec)
        assert isinstance(row_id, int)
        assert row_id > 0

    def test_save_and_retrieve(self, mem_conn):
        rec = rule_context_threshold(160_000, session_id="sess-1")
        save_recommendation(mem_conn, rec)
        rows = get_recommendations(mem_conn)
        assert len(rows) == 1
        assert rows[0]["severity"] == "warning"
        assert rows[0]["session_id"] == "sess-1"
        assert rows[0]["acknowledged"] == 0

    def test_acknowledged_hidden_by_default(self, mem_conn):
        rec = rule_context_threshold(160_000, session_id="sess-2")
        row_id = save_recommendation(mem_conn, rec)
        acknowledge_recommendation(mem_conn, row_id)
        rows = get_recommendations(mem_conn)
        assert len(rows) == 0

    def test_acknowledged_visible_when_requested(self, mem_conn):
        rec = rule_context_threshold(160_000, session_id="sess-3")
        row_id = save_recommendation(mem_conn, rec)
        acknowledge_recommendation(mem_conn, row_id)
        rows = get_recommendations(mem_conn, include_acknowledged=True)
        assert len(rows) == 1
        assert rows[0]["acknowledged"] == 1

    def test_acknowledge_returns_true_on_success(self, mem_conn):
        rec = rule_context_threshold(160_000, session_id="sess-4")
        row_id = save_recommendation(mem_conn, rec)
        result = acknowledge_recommendation(mem_conn, row_id)
        assert result is True

    def test_acknowledge_returns_false_for_missing_id(self, mem_conn):
        result = acknowledge_recommendation(mem_conn, 9999)
        assert result is False

    def test_filter_by_session_id(self, mem_conn):
        rec_a = rule_context_threshold(160_000, session_id="sess-A")
        rec_b = rule_context_threshold(160_000, session_id="sess-B")
        save_recommendation(mem_conn, rec_a)
        save_recommendation(mem_conn, rec_b)
        rows = get_recommendations(mem_conn, session_id="sess-A")
        assert len(rows) == 1
        assert rows[0]["session_id"] == "sess-A"

    def test_multiple_recs_returned_newest_first(self, mem_conn):
        """Two saves; newest-first ordering verified by id (autoincrement)."""
        rec1 = rule_context_threshold(160_000, session_id="s")
        rec2 = rule_high_cost_session(5.0, session_id="s")
        id1 = save_recommendation(mem_conn, rec1)
        id2 = save_recommendation(mem_conn, rec2)
        rows = get_recommendations(mem_conn)
        assert len(rows) == 2
        assert rows[0]["id"] == id2  # newest first

    def test_evidence_round_trips_as_json(self, mem_conn):
        rec = rule_context_threshold(160_000, session_id="s")
        save_recommendation(mem_conn, rec)
        rows = get_recommendations(mem_conn)
        ev = json.loads(rows[0]["evidence"])
        assert ev["context_tokens"] == 160_000

    def test_save_high_cost_rec(self, mem_conn):
        rec = rule_high_cost_session(5.0, session_id="sess-X")
        save_recommendation(mem_conn, rec)
        rows = get_recommendations(mem_conn)
        assert len(rows) == 1
        assert rows[0]["type"] == "high_session_cost"

    def test_save_fanout_rec(self, mem_conn):
        rec = rule_high_subagent_fanout(8, session_id="sess-Y")
        save_recommendation(mem_conn, rec)
        rows = get_recommendations(mem_conn)
        assert len(rows) == 1
        assert rows[0]["type"] == "high_subagent_fanout"


# ---------------------------------------------------------------------------
# Schema integration: recommendations table created by init_db
# ---------------------------------------------------------------------------

class TestRecommendationsTableSchema:
    def test_init_db_creates_recommendations_table(self, tmp_path, monkeypatch):
        """init_db() must create the recommendations table on a fresh DB."""
        import backend.config as cfg
        from backend.db import init_db

        db_file = tmp_path / "test.db"
        original_db = cfg.DB_PATH
        monkeypatch.setattr(cfg, "DB_PATH", db_file)
        # Patch the module-level reference used by get_conn
        import backend.db as db_mod
        monkeypatch.setattr(db_mod, "DB_PATH", db_file)

        try:
            init_db()
            import sqlite3 as _sqlite3
            conn = _sqlite3.connect(str(db_file))
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()}
            conn.close()
            assert "recommendations" in tables
        finally:
            cfg.DB_PATH = original_db
