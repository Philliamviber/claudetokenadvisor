"""
Tests for PR9: recommendation feed API — dedup, severity ordering, acknowledge lifecycle.

Acceptance:
- Each item exposes severity + reason + evidence + suggested_action.
- Acknowledging hides an item from the feed.
- No duplicate spam: only one row per (session_id, type) appears in the feed.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone, timedelta

import pytest

from backend.advisor import (
    acknowledge_recommendation,
    get_feed,
    rule_context_threshold,
    rule_high_cost_session,
    rule_high_subagent_fanout,
    save_recommendation,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def conn():
    """In-memory DB with recommendations table."""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript("""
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
    return c


def _insert(conn, session_id, severity, rec_type, acknowledged=0, hours_ago=0):
    """Insert a recommendation directly, bypassing the rule functions."""
    ts = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
    conn.execute(
        """
        INSERT INTO recommendations
            (session_id, created_at, severity, type, message, reason,
             evidence, suggested_action, estimated_benefit, acknowledged)
        VALUES (?, ?, ?, ?, 'msg', 'reason', '{}', 'action', 'benefit', ?)
        """,
        (session_id, ts, severity, rec_type, acknowledged),
    )
    conn.commit()
    return conn.execute("SELECT last_insert_rowid()").fetchone()[0]


# ---------------------------------------------------------------------------
# get_feed — deduplication
# ---------------------------------------------------------------------------

class TestFeedDedup:
    def test_single_item_returned(self, conn):
        _insert(conn, "s1", "warning", "context_growing")
        feed = get_feed(conn, window_hours=0)
        assert len(feed) == 1

    def test_same_session_type_deduped_to_one(self, conn):
        """Two rows with same (session_id, type) → only the latest appears."""
        _insert(conn, "s1", "info", "context_growing", hours_ago=2)
        _insert(conn, "s1", "info", "context_growing", hours_ago=0)
        feed = get_feed(conn, window_hours=0)
        assert len(feed) == 1

    def test_dedup_keeps_latest(self, conn):
        """Latest id (most recent) should be the surviving row."""
        _insert(conn, "s1", "info", "context_growing", hours_ago=3)
        id2 = _insert(conn, "s1", "info", "context_growing", hours_ago=0)
        feed = get_feed(conn, window_hours=0)
        assert feed[0]["id"] == id2

    def test_different_types_not_deduped(self, conn):
        """Same session but different type → both appear."""
        _insert(conn, "s1", "warning", "context_growing")
        _insert(conn, "s1", "warning", "high_session_cost")
        feed = get_feed(conn, window_hours=0)
        assert len(feed) == 2

    def test_different_sessions_not_deduped(self, conn):
        """Same type, different session → both appear."""
        _insert(conn, "s1", "warning", "context_growing")
        _insert(conn, "s2", "warning", "context_growing")
        feed = get_feed(conn, window_hours=0)
        assert len(feed) == 2

    def test_null_session_ids_group_together(self, conn):
        """Two rows with session_id=None and same type → deduplicated."""
        _insert(conn, None, "info", "context_growing", hours_ago=2)
        _insert(conn, None, "info", "context_growing", hours_ago=0)
        feed = get_feed(conn, window_hours=0)
        assert len(feed) == 1


# ---------------------------------------------------------------------------
# get_feed — severity ordering
# ---------------------------------------------------------------------------

class TestFeedOrdering:
    def test_critical_before_warning_before_info(self, conn):
        _insert(conn, "s1", "info",     "context_growing",        hours_ago=1)
        _insert(conn, "s2", "critical", "context_too_large",      hours_ago=1)
        _insert(conn, "s3", "warning",  "high_session_cost",      hours_ago=1)
        feed = get_feed(conn, window_hours=0)
        assert len(feed) == 3
        severities = [r["severity"] for r in feed]
        assert severities[0] == "critical"
        assert severities[1] == "warning"
        assert severities[2] == "info"

    def test_same_severity_newest_first(self, conn):
        _insert(conn, "s1", "warning", "high_session_cost",   hours_ago=2)
        id2 = _insert(conn, "s2", "warning", "high_subagent_fanout", hours_ago=0)
        feed = get_feed(conn, window_hours=0)
        assert feed[0]["id"] == id2


# ---------------------------------------------------------------------------
# get_feed — acknowledge lifecycle
# ---------------------------------------------------------------------------

class TestFeedAcknowledge:
    def test_acknowledged_hidden_by_default(self, conn):
        id1 = _insert(conn, "s1", "warning", "context_growing")
        acknowledge_recommendation(conn, id1)
        conn.commit()
        feed = get_feed(conn, window_hours=0)
        assert len(feed) == 0

    def test_acknowledged_visible_when_requested(self, conn):
        id1 = _insert(conn, "s1", "warning", "context_growing")
        acknowledge_recommendation(conn, id1)
        conn.commit()
        feed = get_feed(conn, window_hours=0, include_acknowledged=True)
        assert len(feed) == 1
        assert feed[0]["acknowledged"] == 1

    def test_unacknowledged_still_visible_after_other_acked(self, conn):
        id1 = _insert(conn, "s1", "warning", "context_growing")
        _insert(conn, "s2", "info", "context_growing")
        acknowledge_recommendation(conn, id1)
        conn.commit()
        feed = get_feed(conn, window_hours=0)
        assert len(feed) == 1
        assert feed[0]["session_id"] == "s2"

    def test_new_rec_same_type_visible_after_old_acked(self, conn):
        """Acknowledging an old item doesn't block a newer one of the same type."""
        id_old = _insert(conn, "s1", "warning", "context_growing", hours_ago=2)
        acknowledge_recommendation(conn, id_old)
        conn.commit()
        # New recommendation fires later
        _insert(conn, "s1", "warning", "context_growing", hours_ago=0)
        feed = get_feed(conn, window_hours=0)
        assert len(feed) == 1
        assert feed[0]["acknowledged"] == 0


# ---------------------------------------------------------------------------
# get_feed — time window filter
# ---------------------------------------------------------------------------

class TestFeedTimeWindow:
    def test_old_items_excluded_by_window(self, conn):
        _insert(conn, "s1", "warning", "context_growing", hours_ago=48)
        feed = get_feed(conn, window_hours=24)
        assert len(feed) == 0

    def test_recent_items_included(self, conn):
        _insert(conn, "s1", "warning", "context_growing", hours_ago=1)
        feed = get_feed(conn, window_hours=24)
        assert len(feed) == 1

    def test_window_zero_returns_all(self, conn):
        _insert(conn, "s1", "warning", "context_growing", hours_ago=9999)
        feed = get_feed(conn, window_hours=0)
        assert len(feed) == 1


# ---------------------------------------------------------------------------
# get_feed — session filter
# ---------------------------------------------------------------------------

class TestFeedSessionFilter:
    def test_filter_by_session_id(self, conn):
        _insert(conn, "s1", "warning", "context_growing")
        _insert(conn, "s2", "warning", "context_growing")
        feed = get_feed(conn, window_hours=0, session_id="s1")
        assert len(feed) == 1
        assert feed[0]["session_id"] == "s1"


# ---------------------------------------------------------------------------
# get_feed — required fields exposed
# ---------------------------------------------------------------------------

class TestFeedFields:
    def test_all_required_fields_present(self, conn):
        rec = rule_context_threshold(160_000, session_id="s1")
        save_recommendation(conn, rec)
        feed = get_feed(conn, window_hours=0)
        assert len(feed) == 1
        item = feed[0]
        for field in ("id", "severity", "type", "message", "reason",
                      "evidence", "suggested_action", "estimated_benefit",
                      "session_id", "created_at", "acknowledged"):
            assert field in item, f"Missing field: {field}"

    def test_evidence_is_valid_json(self, conn):
        rec = rule_high_cost_session(5.0, session_id="s1")
        save_recommendation(conn, rec)
        feed = get_feed(conn, window_hours=0)
        ev = json.loads(feed[0]["evidence"])
        assert "session_cost" in ev

    def test_empty_feed_when_no_recs(self, conn):
        feed = get_feed(conn, window_hours=24)
        assert feed == []
