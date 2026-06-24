"""
C6 cost side (CTA-021) — Per-agent cost/tokens/sessions ranking.

'Agent' = a sidechain (subagent) session: events with is_sidechain=1.
Ranks distinct subagent session_ids by notional cost (descending).

ROI = distinct files changed / notional cost ($).  Higher means the agent
produced more file edits per dollar.  None when cost is zero.
All notional cost values are estimates.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone

_AGENT_LABEL_RE = re.compile(r"agent-(\d+)", re.IGNORECASE)


def _agent_label(file_path: str | None) -> str:
    m = _AGENT_LABEL_RE.search(file_path or "")
    return f"Agent {m.group(1)}" if m else "Subagent"


def _compute_roi(files_changed: int, total_cost: float) -> tuple[float | None, str]:
    """Return (roi_value, roi_note) for one agent session."""
    if total_cost <= 0:
        return None, "cost is zero — ROI undefined"
    if files_changed == 0:
        return 0.0, "no file changes recorded for this agent"
    roi = round(files_changed / total_cost, 4)
    return roi, "files changed per notional dollar spent (higher is better)"


def get_agent_ranking(conn: sqlite3.Connection, days: int = 7) -> list[dict]:
    """
    Rank subagent sessions by notional cost (descending).

    Returns rows with: rank, session_id, label, total_cost, total_tokens,
    input_tokens, output_tokens, turn_count, files_changed, roi, roi_note.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = conn.execute(
        """
        SELECT
            session_id,
            file_path,
            COUNT(*)                                  AS turn_count,
            COALESCE(SUM(notional_cost), 0)           AS total_cost,
            COALESCE(SUM(
                input_tokens + output_tokens +
                cache_read_input_tokens +
                cache_write_5m_tokens + cache_write_1h_tokens
            ), 0)                                     AS total_tokens,
            COALESCE(SUM(input_tokens), 0)            AS input_tokens,
            COALESCE(SUM(output_tokens), 0)           AS output_tokens,
            COALESCE((
                SELECT COUNT(DISTINCT a.file_path)
                FROM artifacts a
                WHERE a.session_id = events.session_id
            ), 0)                                     AS files_changed
        FROM events
        WHERE is_sidechain = 1
          AND event_type   = 'assistant'
          AND timestamp   >= ?
        GROUP BY session_id
        ORDER BY total_cost DESC
        """,
        (cutoff,),
    ).fetchall()

    result = []
    for i, row in enumerate(rows, 1):
        r = dict(row)
        r["rank"] = i
        r["label"] = _agent_label(r.get("file_path"))
        roi_val, roi_note = _compute_roi(r["files_changed"], float(r["total_cost"]))
        r["roi"] = roi_val
        r["roi_note"] = roi_note
        result.append(r)
    return result


def get_agent_ranking_aggregate(conn: sqlite3.Connection, days: int = 7) -> dict:
    """Aggregate stats for all sidechain agents in the window."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    row = conn.execute(
        """
        SELECT
            COUNT(DISTINCT e.session_id)     AS agent_count,
            COALESCE(SUM(e.notional_cost), 0) AS total_cost,
            COALESCE(SUM(
                e.input_tokens + e.output_tokens +
                e.cache_read_input_tokens +
                e.cache_write_5m_tokens + e.cache_write_1h_tokens
            ), 0)                            AS total_tokens,
            COUNT(*)                         AS total_turns
        FROM events e
        WHERE e.is_sidechain = 1
          AND e.event_type   = 'assistant'
          AND e.timestamp   >= ?
        """,
        (cutoff,),
    ).fetchone()
    return dict(row) if row else {
        "agent_count": 0,
        "total_cost": 0.0,
        "total_tokens": 0,
        "total_turns": 0,
    }
