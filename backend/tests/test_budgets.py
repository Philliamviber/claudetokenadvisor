"""
Tests for PR12: Budget rules + per-scope soft caps (C11, CTA-017).

Acceptance:
- Rules user-editable; status computes against current spend.
- Exactly one deduped feed item per crossing.
- UI/text states the app advises but cannot enforce a live stop.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone, timedelta

import pytest

from backend.budgets import (
    SCOPE_AUTOMATION_RUN,
    SCOPE_REPO_DAILY,
    SCOPE_REPO_WEEKLY,
    SCOPE_SESSION,
    VALID_SCOPE_TYPES,
    _stop_condition_text,
    compute_budget_status,
    evaluate_budget_rules,
    get_current_spend,
    rule_budget_cap,
)


# ---------------------------------------------------------------------------
# In-memory DB helpers
# ---------------------------------------------------------------------------

_EVENTS_DDL = """
CREATE TABLE IF NOT EXISTS events (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid                    TEXT NOT NULL UNIQUE,
    session_id              TEXT NOT NULL,
    timestamp               TEXT NOT NULL,
    repo_name               TEXT,
    notional_cost           REAL,
    event_type              TEXT NOT NULL DEFAULT 'assistant'
);
"""

_RECOMMENDATIONS_DDL = """
CREATE TABLE IF NOT EXISTS recommendations (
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
"""

_BUDGET_RULES_DDL = """
CREATE TABLE IF NOT EXISTS budget_rules (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_type  TEXT NOT NULL,
    scope_value TEXT,
    cap_dollars REAL NOT NULL,
    label       TEXT,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_budget_scope ON budget_rules(scope_type, scope_value);
"""


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(_EVENTS_DDL + _RECOMMENDATIONS_DDL + _BUDGET_RULES_DDL)
    conn.commit()
    return conn


def _insert_event(conn, uuid, session_id, timestamp, notional_cost, repo_name=None):
    conn.execute(
        "INSERT INTO events (uuid, session_id, timestamp, notional_cost, repo_name) "
        "VALUES (?, ?, ?, ?, ?)",
        (uuid, session_id, timestamp, notional_cost, repo_name),
    )


def _insert_rule(
    conn, scope_type, scope_value=None, cap_dollars=1.0, label=None, enabled=1
):
    now = datetime.now(timezone.utc).isoformat()
    cursor = conn.execute(
        "INSERT INTO budget_rules (scope_type, scope_value, cap_dollars, label, enabled, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (scope_type, scope_value, cap_dollars, label, enabled, now, now),
    )
    return cursor.lastrowid


# ---------------------------------------------------------------------------
# TestValidScopeTypes
# ---------------------------------------------------------------------------

class TestValidScopeTypes:
    def test_all_four_scope_types_present(self):
        assert SCOPE_SESSION        in VALID_SCOPE_TYPES
        assert SCOPE_REPO_DAILY     in VALID_SCOPE_TYPES
        assert SCOPE_REPO_WEEKLY    in VALID_SCOPE_TYPES
        assert SCOPE_AUTOMATION_RUN in VALID_SCOPE_TYPES
        assert len(VALID_SCOPE_TYPES) == 4

    def test_invalid_scope_not_present(self):
        assert "global" not in VALID_SCOPE_TYPES
        assert "branch" not in VALID_SCOPE_TYPES


# ---------------------------------------------------------------------------
# TestComputeBudgetStatus
# ---------------------------------------------------------------------------

class TestComputeBudgetStatus:
    def test_well_under_budget(self):
        s = compute_budget_status(10.0, 3.0)
        assert s["over_budget"] is False
        assert s["pct_used"] == 30.0
        assert s["remaining"] == pytest.approx(7.0, abs=1e-6)
        assert s["current_spend"] == pytest.approx(3.0, abs=1e-6)
        assert s["cap_dollars"] == 10.0

    def test_exactly_at_cap(self):
        s = compute_budget_status(5.0, 5.0)
        assert s["over_budget"] is True
        assert s["pct_used"] == 100.0
        assert s["remaining"] == 0.0

    def test_just_under_cap(self):
        s = compute_budget_status(5.0, 4.9999)
        assert s["over_budget"] is False
        assert s["remaining"] > 0

    def test_over_budget_remaining_zero(self):
        s = compute_budget_status(5.0, 7.5)
        assert s["over_budget"] is True
        assert s["remaining"] == 0.0
        assert s["pct_used"] == 150.0

    def test_zero_spend(self):
        s = compute_budget_status(10.0, 0.0)
        assert s["over_budget"] is False
        assert s["pct_used"] == 0.0
        assert s["remaining"] == pytest.approx(10.0, abs=1e-6)

    def test_pct_used_rounds_to_one_decimal(self):
        s = compute_budget_status(3.0, 1.0)
        # 1/3 * 100 = 33.333...  → rounds to 33.3
        assert s["pct_used"] == 33.3


# ---------------------------------------------------------------------------
# TestStopConditionText — "advises only" language required in all scopes
# ---------------------------------------------------------------------------

class TestStopConditionText:
    def _assert_advises_only(self, scope_type):
        text = _stop_condition_text(scope_type, 5.0)
        assert "advises only" in text.lower() or "cannot stop" in text.lower(), (
            f"scope_type={scope_type!r} stop-condition text must mention advisory nature"
        )
        assert "cannot stop a live claude code run" in text.lower(), (
            f"scope_type={scope_type!r} must explicitly state cannot stop live run"
        )

    def test_session_advises_only(self):
        self._assert_advises_only(SCOPE_SESSION)

    def test_repo_daily_advises_only(self):
        self._assert_advises_only(SCOPE_REPO_DAILY)

    def test_repo_weekly_advises_only(self):
        self._assert_advises_only(SCOPE_REPO_WEEKLY)

    def test_automation_run_advises_only(self):
        self._assert_advises_only(SCOPE_AUTOMATION_RUN)

    def test_stop_text_includes_cap_amount(self):
        text = _stop_condition_text(SCOPE_SESSION, 3.50)
        assert "3.50" in text

    def test_unknown_scope_still_advises_only(self):
        text = _stop_condition_text("unknown_scope", 1.0)
        assert "advises only" in text.lower() or "cannot stop" in text.lower()


# ---------------------------------------------------------------------------
# TestRuleBudgetCap — pure function, no DB
# ---------------------------------------------------------------------------

class TestRuleBudgetCap:
    def _make_rule_kwargs(self, **overrides):
        base = dict(
            rule_id=1,
            scope_type=SCOPE_REPO_DAILY,
            scope_value="myrepo",
            cap_dollars=5.0,
            label="My daily cap",
            current_spend=0.0,
            session_id=None,
        )
        base.update(overrides)
        return base

    def test_under_budget_returns_none(self):
        rec = rule_budget_cap(**self._make_rule_kwargs(current_spend=4.99))
        assert rec is None

    def test_at_exactly_cap_returns_warning(self):
        rec = rule_budget_cap(**self._make_rule_kwargs(current_spend=5.0))
        assert rec is not None
        assert rec["severity"] == "warning"

    def test_one_cent_over_cap_returns_warning(self):
        rec = rule_budget_cap(**self._make_rule_kwargs(current_spend=5.01))
        assert rec is not None
        assert rec["severity"] == "warning"

    def test_at_1_5x_cap_returns_critical(self):
        # 5.0 * 1.5 = 7.5
        rec = rule_budget_cap(**self._make_rule_kwargs(current_spend=7.5))
        assert rec is not None
        assert rec["severity"] == "critical"

    def test_above_1_5x_cap_returns_critical(self):
        rec = rule_budget_cap(**self._make_rule_kwargs(current_spend=10.0))
        assert rec is not None
        assert rec["severity"] == "critical"

    def test_type_is_budget_cap_rule_id(self):
        rec = rule_budget_cap(**self._make_rule_kwargs(rule_id=42, current_spend=6.0))
        assert rec is not None
        assert rec["type"] == "budget_cap_42"

    def test_session_id_passed_through(self):
        rec = rule_budget_cap(
            **self._make_rule_kwargs(
                scope_type=SCOPE_SESSION,
                scope_value="sess123",
                session_id="sess123",
                current_spend=6.0,
            )
        )
        assert rec is not None
        assert rec["session_id"] == "sess123"

    def test_evidence_is_valid_json_with_required_fields(self):
        rec = rule_budget_cap(**self._make_rule_kwargs(current_spend=6.0))
        assert rec is not None
        evidence = json.loads(rec["evidence"])
        assert "rule_id" in evidence
        assert "scope_type" in evidence
        assert "cap_dollars" in evidence
        assert "current_spend" in evidence
        assert "over_budget" in evidence
        assert evidence["over_budget"] is True

    def test_suggested_action_mentions_advises_only(self):
        rec = rule_budget_cap(**self._make_rule_kwargs(current_spend=6.0))
        assert rec is not None
        assert "advises only" in rec["suggested_action"].lower() or \
               "cannot stop" in rec["suggested_action"].lower()

    def test_label_used_in_message(self):
        rec = rule_budget_cap(
            **self._make_rule_kwargs(label="My daily cap", current_spend=6.0)
        )
        assert rec is not None
        assert "My daily cap" in rec["message"]

    def test_no_label_uses_scope_type_fallback(self):
        rec = rule_budget_cap(
            **self._make_rule_kwargs(label=None, current_spend=6.0)
        )
        assert rec is not None
        assert SCOPE_REPO_DAILY in rec["message"]

    def test_null_scope_value_accepted(self):
        rec = rule_budget_cap(
            **self._make_rule_kwargs(
                scope_type=SCOPE_REPO_WEEKLY,
                scope_value=None,
                current_spend=6.0,
            )
        )
        assert rec is not None
        assert rec["severity"] == "warning"

    def test_reason_mentions_estimates(self):
        rec = rule_budget_cap(**self._make_rule_kwargs(current_spend=6.0))
        assert rec is not None
        assert "estimate" in rec["reason"].lower()


# ---------------------------------------------------------------------------
# TestGetCurrentSpend — uses in-memory DB with fixtures
# ---------------------------------------------------------------------------

class TestGetCurrentSpend:
    def test_session_scope_returns_total(self):
        conn = _make_conn()
        _insert_event(conn, "e1", "sess-A", "2026-01-01T00:00:00+00:00", 1.50, "repo1")
        _insert_event(conn, "e2", "sess-A", "2026-01-01T01:00:00+00:00", 0.75, "repo1")
        _insert_event(conn, "e3", "sess-B", "2026-01-01T01:00:00+00:00", 9.99, "repo1")
        conn.commit()
        spend = get_current_spend(conn, SCOPE_SESSION, "sess-A")
        assert spend == pytest.approx(2.25, abs=1e-6)

    def test_session_scope_unknown_session_returns_zero(self):
        conn = _make_conn()
        conn.commit()
        spend = get_current_spend(conn, SCOPE_SESSION, "nonexistent")
        assert spend == pytest.approx(0.0, abs=1e-6)

    def test_session_scope_no_scope_value_returns_zero(self):
        conn = _make_conn()
        _insert_event(conn, "e1", "sess-A", "2026-01-01T00:00:00+00:00", 5.0)
        conn.commit()
        spend = get_current_spend(conn, SCOPE_SESSION, None)
        assert spend == pytest.approx(0.0, abs=1e-6)

    def test_repo_daily_filters_by_repo_and_recency(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        recent = (now - timedelta(hours=12)).isoformat()
        old = (now - timedelta(hours=36)).isoformat()
        _insert_event(conn, "e1", "s1", recent, 2.0, "myrepo")
        _insert_event(conn, "e2", "s2", old,    3.0, "myrepo")   # too old
        _insert_event(conn, "e3", "s3", recent, 9.0, "otherrepo")  # wrong repo
        conn.commit()
        spend = get_current_spend(conn, SCOPE_REPO_DAILY, "myrepo")
        assert spend == pytest.approx(2.0, abs=1e-6)

    def test_repo_daily_no_scope_value_sums_all_repos(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        ts = (now - timedelta(hours=1)).isoformat()
        _insert_event(conn, "e1", "s1", ts, 2.0, "repo1")
        _insert_event(conn, "e2", "s2", ts, 3.0, "repo2")
        conn.commit()
        spend = get_current_spend(conn, SCOPE_REPO_DAILY, None)
        assert spend == pytest.approx(5.0, abs=1e-6)

    def test_repo_weekly_includes_last_7_days(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        day3 = (now - timedelta(days=3)).isoformat()
        day8 = (now - timedelta(days=8)).isoformat()   # outside window
        _insert_event(conn, "e1", "s1", day3, 4.0, "repo1")
        _insert_event(conn, "e2", "s2", day8, 9.0, "repo1")  # too old
        conn.commit()
        spend = get_current_spend(conn, SCOPE_REPO_WEEKLY, "repo1")
        assert spend == pytest.approx(4.0, abs=1e-6)

    def test_automation_run_uses_5h_window(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        hour2 = (now - timedelta(hours=2)).isoformat()
        hour6 = (now - timedelta(hours=6)).isoformat()  # outside 5h window
        _insert_event(conn, "e1", "s1", hour2, 1.5)
        _insert_event(conn, "e2", "s2", hour6, 9.0)  # too old
        conn.commit()
        spend = get_current_spend(conn, SCOPE_AUTOMATION_RUN, None)
        assert spend == pytest.approx(1.5, abs=1e-6)

    def test_unknown_scope_returns_zero(self):
        conn = _make_conn()
        conn.commit()
        spend = get_current_spend(conn, "not_a_real_scope", "val")
        assert spend == pytest.approx(0.0, abs=1e-6)

    def test_no_events_returns_zero(self):
        conn = _make_conn()
        conn.commit()
        spend = get_current_spend(conn, SCOPE_REPO_WEEKLY, "emptyrepo")
        assert spend == pytest.approx(0.0, abs=1e-6)


# ---------------------------------------------------------------------------
# TestEvaluateBudgetRules — integration with in-memory DB
# ---------------------------------------------------------------------------

class TestEvaluateBudgetRules:
    def test_no_rules_returns_empty(self):
        conn = _make_conn()
        conn.commit()
        results = evaluate_budget_rules(conn, emit_recommendations=False)
        assert results == []

    def test_disabled_rule_skipped(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        ts = (now - timedelta(hours=1)).isoformat()
        _insert_event(conn, "e1", "s1", ts, 5.0, "repo1")
        _insert_rule(conn, SCOPE_REPO_DAILY, "repo1", cap_dollars=1.0, enabled=0)
        conn.commit()
        results = evaluate_budget_rules(conn, emit_recommendations=False)
        assert results == []

    def test_under_budget_rule_no_recommendation(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        ts = (now - timedelta(hours=1)).isoformat()
        _insert_event(conn, "e1", "s1", ts, 0.5, "repo1")
        _insert_rule(conn, SCOPE_REPO_DAILY, "repo1", cap_dollars=5.0)
        conn.commit()
        results = evaluate_budget_rules(conn, emit_recommendations=True)
        conn.commit()
        assert len(results) == 1
        assert results[0]["recommendation_emitted"] is False
        assert results[0]["status"]["over_budget"] is False
        recs = conn.execute("SELECT COUNT(*) FROM recommendations").fetchone()[0]
        assert recs == 0

    def test_over_budget_rule_emits_recommendation(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        ts = (now - timedelta(hours=1)).isoformat()
        # 6.0 is 120% of cap 5.0 → warning (below 150% critical threshold)
        _insert_event(conn, "e1", "s1", ts, 6.0, "repo1")
        rule_id = _insert_rule(conn, SCOPE_REPO_DAILY, "repo1", cap_dollars=5.0)
        conn.commit()
        results = evaluate_budget_rules(conn, emit_recommendations=True)
        conn.commit()
        assert len(results) == 1
        assert results[0]["recommendation_emitted"] is True
        assert results[0]["status"]["over_budget"] is True
        recs = conn.execute("SELECT * FROM recommendations").fetchall()
        assert len(recs) == 1
        assert recs[0]["type"] == f"budget_cap_{rule_id}"
        assert recs[0]["severity"] == "warning"

    def test_over_budget_at_1_5x_emits_critical(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        ts = (now - timedelta(hours=1)).isoformat()
        _insert_event(conn, "e1", "s1", ts, 7.5, "repo1")  # 7.5 = 5.0 * 1.5
        _insert_rule(conn, SCOPE_REPO_DAILY, "repo1", cap_dollars=5.0)
        conn.commit()
        evaluate_budget_rules(conn, emit_recommendations=True)
        conn.commit()
        rec = conn.execute("SELECT * FROM recommendations").fetchone()
        assert rec["severity"] == "critical"

    def test_result_contains_rule_and_status(self):
        conn = _make_conn()
        _insert_rule(conn, SCOPE_REPO_WEEKLY, "repo1", cap_dollars=2.0, label="Week cap")
        conn.commit()
        results = evaluate_budget_rules(conn, emit_recommendations=False)
        assert len(results) == 1
        result = results[0]
        assert "rule" in result
        assert "status" in result
        assert "recommendation_emitted" in result
        assert result["rule"]["scope_type"] == SCOPE_REPO_WEEKLY
        assert result["rule"]["cap_dollars"] == 2.0
        assert result["rule"]["label"] == "Week cap"

    def test_multiple_rules_all_evaluated(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        ts = (now - timedelta(hours=1)).isoformat()
        _insert_event(conn, "e1", "s1", ts, 3.0, "repo1")
        _insert_event(conn, "e2", "s2", ts, 0.5, "repo2")
        _insert_rule(conn, SCOPE_REPO_DAILY, "repo1", cap_dollars=2.0)  # over
        _insert_rule(conn, SCOPE_REPO_DAILY, "repo2", cap_dollars=5.0)  # under
        conn.commit()
        results = evaluate_budget_rules(conn, emit_recommendations=True)
        conn.commit()
        assert len(results) == 2
        over_count = sum(1 for r in results if r["recommendation_emitted"])
        assert over_count == 1
        recs = conn.execute("SELECT COUNT(*) FROM recommendations").fetchone()[0]
        assert recs == 1

    def test_no_emit_when_flag_false(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        ts = (now - timedelta(hours=1)).isoformat()
        _insert_event(conn, "e1", "s1", ts, 10.0, "repo1")
        _insert_rule(conn, SCOPE_REPO_DAILY, "repo1", cap_dollars=1.0)
        conn.commit()
        results = evaluate_budget_rules(conn, emit_recommendations=False)
        assert results[0]["recommendation_emitted"] is True  # over budget
        recs = conn.execute("SELECT COUNT(*) FROM recommendations").fetchone()[0]
        assert recs == 0  # nothing saved


# ---------------------------------------------------------------------------
# TestDedupExactlyOneFeedItem
# ---------------------------------------------------------------------------

class TestDedupExactlyOneFeedItem:
    """
    Crossing the same rule twice should produce only one active feed item.

    The feed's CTE keeps only MAX(id) per (session_id, type) within the window.
    type = 'budget_cap_{rule_id}' is unique per rule, so each rule gets ≤1 slot.
    """

    def test_crossing_same_rule_twice_produces_one_active_item(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        ts = (now - timedelta(hours=1)).isoformat()
        _insert_event(conn, "e1", "s1", ts, 10.0, "repo1")
        rule_id = _insert_rule(conn, SCOPE_REPO_DAILY, "repo1", cap_dollars=5.0)
        conn.commit()

        # Evaluate twice — emits two rows with same type
        evaluate_budget_rules(conn, emit_recommendations=True)
        evaluate_budget_rules(conn, emit_recommendations=True)
        conn.commit()

        # Two rows inserted
        all_recs = conn.execute("SELECT * FROM recommendations").fetchall()
        assert len(all_recs) == 2

        # But the feed dedup CTE returns only one active item
        from backend.advisor import get_feed
        feed = get_feed(conn, session_id=None, window_hours=24)
        budget_items = [i for i in feed if i["type"] == f"budget_cap_{rule_id}"]
        assert len(budget_items) == 1, (
            "Exactly one deduped feed item must appear per rule crossing"
        )

    def test_distinct_rules_each_get_one_feed_item(self):
        conn = _make_conn()
        now = datetime.now(timezone.utc)
        ts = (now - timedelta(hours=1)).isoformat()
        _insert_event(conn, "e1", "s1", ts, 10.0, "repo1")
        _insert_event(conn, "e2", "s2", ts, 10.0, "repo2")
        rule1_id = _insert_rule(conn, SCOPE_REPO_DAILY, "repo1", cap_dollars=5.0)
        rule2_id = _insert_rule(conn, SCOPE_REPO_DAILY, "repo2", cap_dollars=5.0)
        conn.commit()

        evaluate_budget_rules(conn, emit_recommendations=True)
        conn.commit()

        from backend.advisor import get_feed
        feed = get_feed(conn, session_id=None, window_hours=24)
        types = {i["type"] for i in feed}
        assert f"budget_cap_{rule1_id}" in types
        assert f"budget_cap_{rule2_id}" in types


# ---------------------------------------------------------------------------
# TestNoBudgetsNoNetworkCalls
# ---------------------------------------------------------------------------

class TestBudgetsNoNetworkCalls:
    def test_budgets_imports_no_network_libraries(self):
        import pathlib
        import backend.budgets as mod
        source = pathlib.Path(mod.__file__).read_text(encoding="utf-8")
        network_libs = ["anthropic", "requests", "httpx", "urllib3", "aiohttp", "http.client"]
        for lib in network_libs:
            assert lib not in source, (
                f"budgets.py must not import {lib!r} — no network calls allowed"
            )
