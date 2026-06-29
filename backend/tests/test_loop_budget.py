"""
Tests for PR7: Loop budget and run-level guardrails (FR-006, FR-011).

Acceptance:
- count_session_loops counts code-reviewer Task calls as loop_count
- detect_loop_budget_violation correctly flags threshold crossings
- rule_loop_budget returns Recommendation with advisory-only language
- populate_loop_count_for_run updates pr_runs.loop_count from command_events
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from backend.runaway import (
    LOOP_BUDGET_DEFAULTS,
    count_session_loops,
    detect_loop_budget_violation,
    populate_loop_count_for_run,
)
from backend.advisor import rule_loop_budget


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

_CMD_EVENTS_DDL = """
CREATE TABLE IF NOT EXISTS command_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_uuid  TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    tool_use_id TEXT NOT NULL UNIQUE,
    tool_name   TEXT NOT NULL,
    command     TEXT,
    agent_name  TEXT,
    is_error    INTEGER NOT NULL DEFAULT 0,
    error_text  TEXT,
    error_sig   TEXT,
    timestamp   TEXT NOT NULL
);
"""

_PR_RUNS_DDL = """
CREATE TABLE IF NOT EXISTS pr_runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id           TEXT,
    pr_number        INTEGER,
    session_id       TEXT,
    repo             TEXT,
    branch           TEXT,
    flag_status      TEXT,
    status           TEXT,
    review_score     INTEGER,
    notional_cost    REAL,
    total_tokens     INTEGER,
    runtime_minutes  REAL,
    loop_count       INTEGER,
    efficiency_score REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_pr_runs_unique ON pr_runs(run_id, pr_number);
"""


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(_CMD_EVENTS_DDL + _PR_RUNS_DDL)
    conn.commit()
    return conn


def _insert_command_event(
    conn,
    session_id,
    tool_name,
    tool_use_id,
    agent_name=None,
    timestamp="2026-01-01T00:00:00",
):
    conn.execute(
        """
        INSERT INTO command_events
            (event_uuid, session_id, tool_use_id, tool_name, agent_name, timestamp)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (f"ev-{tool_use_id}", session_id, tool_use_id, tool_name, agent_name, timestamp),
    )


def _insert_pr_run(conn, run_id, pr_number, session_id=None, notional_cost=0.0):
    conn.execute(
        """
        INSERT INTO pr_runs (run_id, pr_number, session_id, notional_cost)
        VALUES (?, ?, ?, ?)
        """,
        (run_id, pr_number, session_id, notional_cost),
    )


# ---------------------------------------------------------------------------
# TestLoopBudgetDefaults
# ---------------------------------------------------------------------------

class TestLoopBudgetDefaults:
    def test_all_keys_present(self):
        assert "max_fix_cycles" in LOOP_BUDGET_DEFAULTS
        assert "max_code_reviewer_calls" in LOOP_BUDGET_DEFAULTS
        assert "max_runtime_minutes_per_pr" in LOOP_BUDGET_DEFAULTS
        assert "max_notional_cost_per_pr" in LOOP_BUDGET_DEFAULTS

    def test_default_values(self):
        assert LOOP_BUDGET_DEFAULTS["max_fix_cycles"] == 2
        assert LOOP_BUDGET_DEFAULTS["max_code_reviewer_calls"] == 1
        assert LOOP_BUDGET_DEFAULTS["max_runtime_minutes_per_pr"] == pytest.approx(15.0)
        assert LOOP_BUDGET_DEFAULTS["max_notional_cost_per_pr"] == pytest.approx(6.00)


# ---------------------------------------------------------------------------
# TestCountSessionLoops
# ---------------------------------------------------------------------------

class TestCountSessionLoops:
    def test_no_events_returns_zeros(self):
        conn = _make_conn()
        result = count_session_loops(conn, "sess-1")
        assert result["session_id"] == "sess-1"
        assert result["code_reviewer_calls"] == 0
        assert result["subagent_calls"] == 0
        assert result["loop_count"] == 0

    def test_counts_code_reviewer_task_calls(self):
        conn = _make_conn()
        _insert_command_event(conn, "sess-1", "Task", "tu-1", agent_name="code-reviewer")
        _insert_command_event(conn, "sess-1", "Task", "tu-2", agent_name="code-reviewer")
        conn.commit()
        result = count_session_loops(conn, "sess-1")
        assert result["code_reviewer_calls"] == 2
        assert result["loop_count"] == 2

    def test_counts_all_task_rows_as_subagent_calls(self):
        conn = _make_conn()
        _insert_command_event(conn, "sess-1", "Task", "tu-1", agent_name="code-reviewer")
        _insert_command_event(conn, "sess-1", "Task", "tu-2", agent_name="implementer")
        _insert_command_event(conn, "sess-1", "Task", "tu-3", agent_name="debugger")
        conn.commit()
        result = count_session_loops(conn, "sess-1")
        assert result["subagent_calls"] == 3
        assert result["code_reviewer_calls"] == 1

    def test_non_task_tools_excluded(self):
        conn = _make_conn()
        _insert_command_event(conn, "sess-1", "Bash", "tu-1")
        _insert_command_event(conn, "sess-1", "Edit", "tu-2")
        _insert_command_event(conn, "sess-1", "Read", "tu-3")
        conn.commit()
        result = count_session_loops(conn, "sess-1")
        assert result["subagent_calls"] == 0
        assert result["code_reviewer_calls"] == 0

    def test_sessions_are_isolated(self):
        conn = _make_conn()
        _insert_command_event(conn, "sess-A", "Task", "tu-1", agent_name="code-reviewer")
        _insert_command_event(conn, "sess-B", "Task", "tu-2", agent_name="code-reviewer")
        _insert_command_event(conn, "sess-B", "Task", "tu-3", agent_name="code-reviewer")
        conn.commit()
        a = count_session_loops(conn, "sess-A")
        b = count_session_loops(conn, "sess-B")
        assert a["code_reviewer_calls"] == 1
        assert b["code_reviewer_calls"] == 2

    def test_case_insensitive_agent_name_matching(self):
        conn = _make_conn()
        _insert_command_event(conn, "sess-1", "Task", "tu-1", agent_name="Code-Reviewer")
        conn.commit()
        result = count_session_loops(conn, "sess-1")
        assert result["code_reviewer_calls"] == 1

    def test_loop_count_equals_code_reviewer_calls(self):
        conn = _make_conn()
        _insert_command_event(conn, "sess-1", "Task", "tu-1", agent_name="code-reviewer")
        conn.commit()
        result = count_session_loops(conn, "sess-1")
        assert result["loop_count"] == result["code_reviewer_calls"]

    def test_null_agent_name_not_counted_as_reviewer(self):
        conn = _make_conn()
        _insert_command_event(conn, "sess-1", "Task", "tu-1", agent_name=None)
        conn.commit()
        result = count_session_loops(conn, "sess-1")
        assert result["code_reviewer_calls"] == 0
        assert result["subagent_calls"] == 1


# ---------------------------------------------------------------------------
# TestDetectLoopBudgetViolation
# ---------------------------------------------------------------------------

class TestDetectLoopBudgetViolation:
    def test_within_budget_no_violations(self):
        conn = _make_conn()
        result = detect_loop_budget_violation(
            conn, "sess-1", runtime_minutes=10.0, notional_cost=2.0
        )
        assert result["over_budget"] is False
        assert result["violations"] == []

    def test_over_code_reviewer_limit_flags_violation(self):
        conn = _make_conn()
        _insert_command_event(conn, "sess-1", "Task", "tu-1", agent_name="code-reviewer")
        _insert_command_event(conn, "sess-1", "Task", "tu-2", agent_name="code-reviewer")
        conn.commit()
        result = detect_loop_budget_violation(conn, "sess-1")
        assert result["over_budget"] is True
        violated = [v["threshold"] for v in result["violations"]]
        assert "max_code_reviewer_calls" in violated

    def test_over_runtime_flags_violation(self):
        conn = _make_conn()
        result = detect_loop_budget_violation(conn, "sess-1", runtime_minutes=20.0)
        assert result["over_budget"] is True
        violated = [v["threshold"] for v in result["violations"]]
        assert "max_runtime_minutes_per_pr" in violated

    def test_over_cost_flags_violation(self):
        conn = _make_conn()
        result = detect_loop_budget_violation(conn, "sess-1", notional_cost=7.0)
        assert result["over_budget"] is True
        violated = [v["threshold"] for v in result["violations"]]
        assert "max_notional_cost_per_pr" in violated

    def test_at_exact_limit_no_violation(self):
        conn = _make_conn()
        # Exactly at limit (>= required to flag, not >)
        result = detect_loop_budget_violation(
            conn, "sess-1",
            runtime_minutes=15.0,
            notional_cost=6.00,
        )
        assert result["over_budget"] is False

    def test_custom_thresholds_respected(self):
        conn = _make_conn()
        _insert_command_event(conn, "sess-1", "Task", "tu-1", agent_name="code-reviewer")
        _insert_command_event(conn, "sess-1", "Task", "tu-2", agent_name="code-reviewer")
        conn.commit()
        lenient = {
            "max_fix_cycles": 10,
            "max_code_reviewer_calls": 5,
            "max_runtime_minutes_per_pr": 60.0,
            "max_notional_cost_per_pr": 50.0,
        }
        result = detect_loop_budget_violation(conn, "sess-1", thresholds=lenient)
        assert result["over_budget"] is False

    def test_returns_loop_metrics_and_thresholds(self):
        conn = _make_conn()
        result = detect_loop_budget_violation(conn, "sess-1")
        assert "loop_metrics" in result
        assert "thresholds" in result
        assert result["loop_metrics"]["session_id"] == "sess-1"

    def test_violation_contains_limit_and_actual(self):
        conn = _make_conn()
        result = detect_loop_budget_violation(conn, "sess-1", notional_cost=10.0)
        assert result["over_budget"] is True
        v = result["violations"][0]
        assert "limit" in v
        assert "actual" in v


# ---------------------------------------------------------------------------
# TestRuleLoopBudget
# ---------------------------------------------------------------------------

class TestRuleLoopBudget:
    def test_within_budget_returns_none(self):
        rec = rule_loop_budget(loop_count=0, code_reviewer_calls=0)
        assert rec is None

    def test_at_limit_returns_none(self):
        rec = rule_loop_budget(loop_count=1, code_reviewer_calls=1)
        assert rec is None

    def test_over_code_reviewer_calls_returns_recommendation(self):
        rec = rule_loop_budget(loop_count=2, code_reviewer_calls=2)
        assert rec is not None
        assert rec["type"] == "loop_budget_exceeded"

    def test_over_fix_cycles_only_returns_recommendation(self):
        rec = rule_loop_budget(loop_count=3, code_reviewer_calls=0)
        assert rec is not None

    def test_over_runtime_returns_recommendation(self):
        rec = rule_loop_budget(loop_count=0, code_reviewer_calls=0, runtime_minutes=20.0)
        assert rec is not None

    def test_over_cost_returns_recommendation(self):
        rec = rule_loop_budget(loop_count=0, code_reviewer_calls=0, notional_cost=7.0)
        assert rec is not None

    def test_suggested_action_mentions_advises_only(self):
        rec = rule_loop_budget(loop_count=5, code_reviewer_calls=5)
        assert rec is not None
        text = rec["suggested_action"].lower()
        assert "advises only" in text or "cannot stop" in text

    def test_evidence_is_valid_json_with_required_fields(self):
        rec = rule_loop_budget(loop_count=3, code_reviewer_calls=3, notional_cost=7.0)
        assert rec is not None
        ev = json.loads(rec["evidence"])
        assert "loop_count" in ev
        assert "code_reviewer_calls" in ev
        assert "thresholds" in ev
        assert "violations" in ev

    def test_one_violation_gives_warning_severity(self):
        rec = rule_loop_budget(loop_count=0, code_reviewer_calls=2)
        assert rec is not None
        assert rec["severity"] == "warning"

    def test_two_or_more_violations_give_critical_severity(self):
        rec = rule_loop_budget(
            loop_count=5, code_reviewer_calls=5, notional_cost=10.0, runtime_minutes=30.0
        )
        assert rec is not None
        assert rec["severity"] == "critical"

    def test_session_id_passed_through(self):
        rec = rule_loop_budget(session_id="sess-xyz", loop_count=5, code_reviewer_calls=5)
        assert rec is not None
        assert rec["session_id"] == "sess-xyz"

    def test_custom_thresholds_respected(self):
        lenient = {
            "max_fix_cycles": 10,
            "max_code_reviewer_calls": 5,
            "max_runtime_minutes_per_pr": 60.0,
            "max_notional_cost_per_pr": 50.0,
        }
        rec = rule_loop_budget(loop_count=3, code_reviewer_calls=3, thresholds=lenient)
        assert rec is None

    def test_reason_mentions_estimates(self):
        rec = rule_loop_budget(loop_count=3, code_reviewer_calls=3)
        assert rec is not None
        assert "estimate" in rec["reason"].lower()


# ---------------------------------------------------------------------------
# TestPopulateLoopCount
# ---------------------------------------------------------------------------

class TestPopulateLoopCount:
    def test_updates_pr_run_loop_count(self):
        conn = _make_conn()
        _insert_pr_run(conn, "run-1", 0, "sess-A")
        _insert_command_event(conn, "sess-A", "Task", "tu-1", agent_name="code-reviewer")
        _insert_command_event(conn, "sess-A", "Task", "tu-2", agent_name="code-reviewer")
        conn.commit()

        updated = populate_loop_count_for_run(conn, "run-1")
        assert updated == 1

        row = conn.execute(
            "SELECT loop_count FROM pr_runs WHERE run_id = 'run-1' AND pr_number = 0"
        ).fetchone()
        assert row["loop_count"] == 2

    def test_pr_run_without_session_skipped(self):
        conn = _make_conn()
        _insert_pr_run(conn, "run-1", 0, session_id=None)
        conn.commit()

        updated = populate_loop_count_for_run(conn, "run-1")
        assert updated == 0

    def test_multiple_pr_runs_each_updated(self):
        conn = _make_conn()
        _insert_pr_run(conn, "run-1", 0, "sess-A")
        _insert_pr_run(conn, "run-1", 1, "sess-B")
        _insert_command_event(conn, "sess-A", "Task", "tu-1", agent_name="code-reviewer")
        _insert_command_event(conn, "sess-B", "Task", "tu-2", agent_name="code-reviewer")
        _insert_command_event(conn, "sess-B", "Task", "tu-3", agent_name="code-reviewer")
        conn.commit()

        updated = populate_loop_count_for_run(conn, "run-1")
        assert updated == 2

        rows = conn.execute(
            "SELECT pr_number, loop_count FROM pr_runs WHERE run_id='run-1' ORDER BY pr_number"
        ).fetchall()
        assert rows[0]["loop_count"] == 1
        assert rows[1]["loop_count"] == 2

    def test_zero_loops_when_no_reviewer_calls(self):
        conn = _make_conn()
        _insert_pr_run(conn, "run-1", 0, "sess-A")
        conn.commit()

        populate_loop_count_for_run(conn, "run-1")
        row = conn.execute("SELECT loop_count FROM pr_runs WHERE run_id='run-1'").fetchone()
        assert row["loop_count"] == 0

    def test_returns_count_of_updated_rows(self):
        conn = _make_conn()
        _insert_pr_run(conn, "run-1", 0, "sess-A")
        _insert_pr_run(conn, "run-1", 1, "sess-B")
        _insert_pr_run(conn, "run-1", 2, session_id=None)
        conn.commit()

        updated = populate_loop_count_for_run(conn, "run-1")
        assert updated == 2  # sess-A and sess-B updated; None skipped
