"""
Tests for PR17: Runaway detection + cost-per-artifact + risk/ROI backfill.

Acceptance:
  - error≥3 AND no file change → critical stop
  - cost-since-change≥$2 AND events≥20 → warning
  - cost_per_file_changed computes
  - risk score gains all five factors (partial_signals drops to False)
  - agent ROI computes from artifact count
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from backend.runaway import (
    ERROR_CRITICAL,
    COST_WARN,
    EVENTS_WARN,
    get_runaway_evidence,
    detect_runaway,
)
from backend.risk import (
    _errors_component,
    _cost_no_change_component,
    compute_session_risk,
    WEIGHT_ERRORS,
    WEIGHT_COST_NO_CHANGE,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def mem_db():
    """In-memory SQLite with the CTA schema."""
    from backend.db import init_db, get_conn
    import backend.db as db_module

    orig_path = db_module.DB_PATH
    db_module.DB_PATH = ":memory:"

    import sqlite3 as _sqlite3
    conn = _sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = _sqlite3.Row

    # Run DDL directly to avoid file-path issues with init_db()
    from backend.db import DDL
    conn.executescript(DDL)
    conn.commit()

    yield conn

    conn.close()
    db_module.DB_PATH = orig_path


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ago_iso(seconds: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


def _insert_session(conn, session_id="sess-test"):
    conn.execute(
        """
        INSERT OR IGNORE INTO sessions (session_id, file_path, start_time, event_count)
        VALUES (?, 'test.jsonl', ?, 1)
        """,
        (session_id, _now_iso()),
    )
    conn.commit()


def _insert_event(conn, session_id, ts, notional_cost=0.0, event_type="assistant"):
    import uuid
    uid = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO events (uuid, session_id, file_path, event_type, timestamp,
                            is_sidechain, notional_cost)
        VALUES (?, ?, 'test.jsonl', ?, ?, 0, ?)
        """,
        (uid, session_id, event_type, ts, notional_cost),
    )
    conn.commit()
    return uid


def _insert_command_event(conn, session_id, is_error=False, error_sig=""):
    import uuid
    tu_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO command_events
            (event_uuid, session_id, tool_use_id, tool_name, timestamp, is_error, error_sig)
        VALUES (?, ?, ?, 'Bash', ?, ?, ?)
        """,
        (str(uuid.uuid4()), session_id, tu_id, _now_iso(), int(is_error), error_sig),
    )
    conn.commit()


def _insert_artifact(conn, session_id, file_path="/a.py", ts=None):
    import uuid
    conn.execute(
        """
        INSERT INTO artifacts
            (event_uuid, session_id, tool_use_id, artifact_type, file_path, timestamp)
        VALUES (?, ?, ?, 'edit', ?, ?)
        """,
        (str(uuid.uuid4()), session_id, str(uuid.uuid4()), file_path, ts or _now_iso()),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# _errors_component
# ---------------------------------------------------------------------------

class TestErrorsComponent:
    def test_zero(self):
        assert _errors_component(0) == 0

    def test_one(self):
        assert _errors_component(1) == 5

    def test_two(self):
        assert _errors_component(2) == 5

    def test_three(self):
        assert _errors_component(3) == 12

    def test_four(self):
        assert _errors_component(4) == 12

    def test_five(self):
        assert _errors_component(5) == 20

    def test_above_five(self):
        assert _errors_component(10) == 20

    def test_max_equals_weight(self):
        assert _errors_component(5) == WEIGHT_ERRORS


# ---------------------------------------------------------------------------
# _cost_no_change_component
# ---------------------------------------------------------------------------

class TestCostNoChangeComponent:
    def test_zero(self):
        assert _cost_no_change_component(0.0) == 0

    def test_tiny_positive(self):
        assert _cost_no_change_component(0.001) == 3

    def test_at_50_cents(self):
        assert _cost_no_change_component(0.5) == 8

    def test_between_50c_and_2(self):
        assert _cost_no_change_component(1.0) == 8

    def test_at_2_dollars(self):
        assert _cost_no_change_component(2.0) == 15

    def test_above_2_dollars(self):
        assert _cost_no_change_component(5.0) == 15

    def test_max_equals_weight(self):
        assert _cost_no_change_component(2.0) == WEIGHT_COST_NO_CHANGE


# ---------------------------------------------------------------------------
# compute_session_risk — five-factor mode
# ---------------------------------------------------------------------------

class TestComputeSessionRiskFiveFactors:
    def test_partial_signals_false_when_both_new_factors_provided(self):
        result = compute_session_risk(repeated_errors=0, cost_since_last_change=0.0)
        assert result["partial_signals"] is False

    def test_partial_signals_true_when_errors_missing(self):
        result = compute_session_risk(cost_since_last_change=0.0)
        assert result["partial_signals"] is True

    def test_partial_signals_true_when_cost_missing(self):
        result = compute_session_risk(repeated_errors=0)
        assert result["partial_signals"] is True

    def test_partial_signals_true_when_both_missing(self):
        result = compute_session_risk()
        assert result["partial_signals"] is True

    def test_critical_reachable_with_all_five_factors(self):
        result = compute_session_risk(
            peak_context_tokens=180_000,   # 30
            max_subagent_fanout=6,          # 25
            weekly_pct=95.0,               # 10
            repeated_errors=5,             # 20
            cost_since_last_change=2.0,    # 15
        )
        assert result["score"] == 100
        assert result["level"] == "critical"
        assert result["partial_signals"] is False

    def test_all_five_max_sums_to_100(self):
        result = compute_session_risk(
            peak_context_tokens=200_000,
            max_subagent_fanout=10,
            weekly_pct=100.0,
            repeated_errors=10,
            cost_since_last_change=5.0,
        )
        assert result["score"] == 100

    def test_errors_factor_contributes_to_score(self):
        no_errors = compute_session_risk(
            repeated_errors=0, cost_since_last_change=0.0,
        )
        with_errors = compute_session_risk(
            repeated_errors=3, cost_since_last_change=0.0,
        )
        assert with_errors["score"] > no_errors["score"]

    def test_cost_factor_contributes_to_score(self):
        no_cost = compute_session_risk(
            repeated_errors=0, cost_since_last_change=0.0,
        )
        with_cost = compute_session_risk(
            repeated_errors=0, cost_since_last_change=2.0,
        )
        assert with_cost["score"] > no_cost["score"]

    def test_errors_factor_available_true_when_provided(self):
        result = compute_session_risk(
            repeated_errors=3, cost_since_last_change=0.0,
        )
        errors_factor = next(f for f in result["factors"] if f["name"] == "repeated_errors")
        assert errors_factor["available"] is True
        assert errors_factor["contribution"] == 12

    def test_cost_factor_available_true_when_provided(self):
        result = compute_session_risk(
            repeated_errors=0, cost_since_last_change=2.0,
        )
        cost_factor = next(f for f in result["factors"] if f["name"] == "cost_since_last_change")
        assert cost_factor["available"] is True
        assert cost_factor["contribution"] == 15

    def test_score_equals_sum_of_contributions_five_factors(self):
        result = compute_session_risk(
            peak_context_tokens=100_000,
            max_subagent_fanout=3,
            weekly_pct=80.0,
            repeated_errors=3,
            cost_since_last_change=0.5,
        )
        total = sum(f["contribution"] for f in result["factors"])
        assert result["score"] == total


# ---------------------------------------------------------------------------
# get_runaway_evidence
# ---------------------------------------------------------------------------

class TestGetRunawayEvidence:
    def test_empty_session_returns_zero_evidence(self, mem_db):
        _insert_session(mem_db)
        ev = get_runaway_evidence(mem_db, "sess-test")
        assert ev["error_count"] == 0
        assert ev["distinct_error_sigs"] == 0
        assert ev["distinct_files_changed"] == 0
        assert ev["last_file_change_ts"] is None
        assert ev["cost_per_file_changed"] is None

    def test_error_count_from_command_events(self, mem_db):
        _insert_session(mem_db)
        _insert_command_event(mem_db, "sess-test", is_error=True, error_sig="err-a")
        _insert_command_event(mem_db, "sess-test", is_error=True, error_sig="err-b")
        _insert_command_event(mem_db, "sess-test", is_error=False, error_sig="")
        ev = get_runaway_evidence(mem_db, "sess-test")
        assert ev["error_count"] == 2
        assert ev["distinct_error_sigs"] == 2

    def test_distinct_error_sigs_deduplicates(self, mem_db):
        _insert_session(mem_db)
        _insert_command_event(mem_db, "sess-test", is_error=True, error_sig="same-err")
        _insert_command_event(mem_db, "sess-test", is_error=True, error_sig="same-err")
        ev = get_runaway_evidence(mem_db, "sess-test")
        assert ev["error_count"] == 2
        assert ev["distinct_error_sigs"] == 1

    def test_distinct_files_changed(self, mem_db):
        _insert_session(mem_db)
        _insert_artifact(mem_db, "sess-test", "/a.py")
        _insert_artifact(mem_db, "sess-test", "/b.py")
        _insert_artifact(mem_db, "sess-test", "/a.py")  # duplicate
        ev = get_runaway_evidence(mem_db, "sess-test")
        assert ev["distinct_files_changed"] == 2

    def test_cost_per_file_changed(self, mem_db):
        _insert_session(mem_db)
        ts = _ago_iso(600)
        _insert_event(mem_db, "sess-test", ts, notional_cost=2.0)
        _insert_artifact(mem_db, "sess-test", "/a.py")
        _insert_artifact(mem_db, "sess-test", "/b.py")
        ev = get_runaway_evidence(mem_db, "sess-test")
        assert ev["distinct_files_changed"] == 2
        assert ev["total_session_cost"] == pytest.approx(2.0)
        assert ev["cost_per_file_changed"] == pytest.approx(1.0)

    def test_cost_per_file_changed_none_when_no_files(self, mem_db):
        _insert_session(mem_db)
        _insert_event(mem_db, "sess-test", _now_iso(), notional_cost=1.0)
        ev = get_runaway_evidence(mem_db, "sess-test")
        assert ev["cost_per_file_changed"] is None

    def test_cost_since_last_change_uses_artifact_timestamp(self, mem_db):
        _insert_session(mem_db)
        early_ts = _ago_iso(1000)
        late_ts = _ago_iso(200)

        _insert_event(mem_db, "sess-test", early_ts, notional_cost=1.0)
        _insert_artifact(mem_db, "sess-test", "/x.py", ts=_ago_iso(500))
        _insert_event(mem_db, "sess-test", late_ts, notional_cost=0.5)

        ev = get_runaway_evidence(mem_db, "sess-test")
        # Only the late event (after the artifact) counts for cost_since
        assert ev["cost_since_last_change"] == pytest.approx(0.5)
        assert ev["events_since_last_change"] == 1

    def test_no_files_means_all_events_count_for_since(self, mem_db):
        _insert_session(mem_db)
        _insert_event(mem_db, "sess-test", _ago_iso(300), notional_cost=0.3)
        _insert_event(mem_db, "sess-test", _ago_iso(100), notional_cost=0.7)
        ev = get_runaway_evidence(mem_db, "sess-test")
        assert ev["cost_since_last_change"] == pytest.approx(1.0)
        assert ev["events_since_last_change"] == 2


# ---------------------------------------------------------------------------
# detect_runaway
# ---------------------------------------------------------------------------

class TestDetectRunaway:
    def test_healthy_session_not_runaway(self, mem_db):
        _insert_session(mem_db)
        _insert_artifact(mem_db, "sess-test", "/a.py")
        result = detect_runaway(mem_db, "sess-test")
        assert result["is_runaway"] is False
        assert result["severity"] is None
        assert result["stop_recommended"] is False

    def test_critical_on_errors_no_change(self, mem_db):
        _insert_session(mem_db)
        for i in range(ERROR_CRITICAL):
            _insert_command_event(mem_db, "sess-test", is_error=True, error_sig=f"err-{i}")
        result = detect_runaway(mem_db, "sess-test")
        assert result["is_runaway"] is True
        assert result["severity"] == "critical"
        assert result["rule_triggered"] == "repeated_errors_no_change"
        assert result["stop_recommended"] is True

    def test_critical_requires_no_file_changes(self, mem_db):
        _insert_session(mem_db)
        for i in range(ERROR_CRITICAL):
            _insert_command_event(mem_db, "sess-test", is_error=True, error_sig=f"err-{i}")
        _insert_artifact(mem_db, "sess-test", "/a.py")
        result = detect_runaway(mem_db, "sess-test")
        # Has file changes → NOT critical (file was changed)
        assert result["severity"] != "critical"

    def test_warning_on_cost_and_events(self, mem_db):
        _insert_session(mem_db)
        # No file changes, many events, high cost
        cost_per_event = (COST_WARN + 0.1) / EVENTS_WARN
        for _ in range(EVENTS_WARN):
            _insert_event(mem_db, "sess-test", _now_iso(), notional_cost=cost_per_event)
        result = detect_runaway(mem_db, "sess-test")
        assert result["is_runaway"] is True
        assert result["severity"] == "warning"
        assert result["rule_triggered"] == "cost_since_change_high"
        assert result["stop_recommended"] is False

    def test_warning_requires_both_cost_and_event_count(self, mem_db):
        _insert_session(mem_db)
        # High cost but too few events
        _insert_event(mem_db, "sess-test", _now_iso(), notional_cost=COST_WARN + 1.0)
        result = detect_runaway(mem_db, "sess-test")
        # Only 1 event → does NOT trigger warning (need ≥ EVENTS_WARN)
        assert result["severity"] != "warning"

    def test_critical_takes_priority_over_warning(self, mem_db):
        _insert_session(mem_db)
        # Both rules fire: many distinct errors AND high cost/events
        for i in range(ERROR_CRITICAL):
            _insert_command_event(mem_db, "sess-test", is_error=True, error_sig=f"err-{i}")
        cost_per_event = (COST_WARN + 0.1) / EVENTS_WARN
        for _ in range(EVENTS_WARN):
            _insert_event(mem_db, "sess-test", _now_iso(), notional_cost=cost_per_event)
        result = detect_runaway(mem_db, "sess-test")
        assert result["severity"] == "critical"

    def test_evidence_always_returned(self, mem_db):
        _insert_session(mem_db)
        result = detect_runaway(mem_db, "sess-test")
        ev = result["evidence"]
        for key in (
            "error_count", "distinct_error_sigs", "last_file_change_ts",
            "cost_since_last_change", "events_since_last_change",
            "total_session_cost", "distinct_files_changed", "cost_per_file_changed",
        ):
            assert key in ev, f"Missing evidence key: {key}"

    def test_session_id_propagated(self, mem_db):
        _insert_session(mem_db, "sess-xyz")
        result = detect_runaway(mem_db, "sess-xyz")
        assert result["session_id"] == "sess-xyz"

    def test_two_events_below_threshold_not_warning(self, mem_db):
        _insert_session(mem_db)
        _insert_event(mem_db, "sess-test", _now_iso(), notional_cost=0.1)
        _insert_event(mem_db, "sess-test", _now_iso(), notional_cost=0.1)
        result = detect_runaway(mem_db, "sess-test")
        assert result["is_runaway"] is False


# ---------------------------------------------------------------------------
# Agent ROI
# ---------------------------------------------------------------------------

class TestAgentROI:
    def _make_sidechain_event(self, conn, session_id, file_path, cost, ts=None):
        import uuid
        uid = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO events (
                uuid, session_id, file_path, event_type, timestamp,
                is_sidechain, notional_cost, input_tokens, output_tokens,
                cache_read_input_tokens, cache_write_5m_tokens, cache_write_1h_tokens
            ) VALUES (?, ?, ?, 'assistant', ?, 1, ?, 0, 0, 0, 0, 0)
            """,
            (uid, session_id, file_path, ts or _now_iso(), cost),
        )
        conn.commit()
        return uid

    def test_roi_computed_when_files_changed(self, mem_db):
        from backend.agents import get_agent_ranking
        session_id = "sub-sess-roi"
        self._make_sidechain_event(mem_db, session_id, "agent-1.jsonl", 1.0)
        _insert_artifact(mem_db, session_id, "/a.py")
        _insert_artifact(mem_db, session_id, "/b.py")

        rows = get_agent_ranking(mem_db, days=365)
        assert len(rows) == 1
        r = rows[0]
        assert r["files_changed"] == 2
        assert r["roi"] == pytest.approx(2.0)
        assert "files changed per" in r["roi_note"]

    def test_roi_zero_when_no_files(self, mem_db):
        from backend.agents import get_agent_ranking
        session_id = "sub-sess-no-files"
        self._make_sidechain_event(mem_db, session_id, "agent-1.jsonl", 1.0)

        rows = get_agent_ranking(mem_db, days=365)
        assert len(rows) == 1
        assert rows[0]["roi"] == 0.0
        assert "no file changes" in rows[0]["roi_note"]

    def test_roi_none_when_zero_cost(self, mem_db):
        from backend.agents import get_agent_ranking
        session_id = "sub-sess-zero-cost"
        self._make_sidechain_event(mem_db, session_id, "agent-2.jsonl", 0.0)
        _insert_artifact(mem_db, session_id, "/x.py")

        rows = get_agent_ranking(mem_db, days=365)
        assert len(rows) == 1
        assert rows[0]["roi"] is None

    def test_ranking_includes_files_changed_column(self, mem_db):
        from backend.agents import get_agent_ranking
        session_id = "sub-sess-cols"
        self._make_sidechain_event(mem_db, session_id, "agent-1.jsonl", 0.5)

        rows = get_agent_ranking(mem_db, days=365)
        assert "files_changed" in rows[0]
        assert "roi" in rows[0]
        assert "roi_note" in rows[0]
