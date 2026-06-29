"""
C8 — Runaway/wasted-loop detection (CTA-024).

Detects spinning sessions: many errors without file changes, or high cost
accrued since the last time a file was written.

Also provides FR-006/FR-011 loop-budget counting: implement→review→fix cycles
and subagent (Task tool_use) calls per session, with configurable thresholds.

Evidence is always returned so callers can surface it transparently.
"""
from __future__ import annotations

import sqlite3
from typing import Optional


# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------

ERROR_CRITICAL = 3     # distinct error sigs → critical stop rule
COST_WARN = 2.0        # $ cost since last change → warning rule
EVENTS_WARN = 20       # events since last change → warning rule

# ---------------------------------------------------------------------------
# Loop budget defaults (FR-006/FR-011)
# ---------------------------------------------------------------------------

LOOP_BUDGET_DEFAULTS: dict = {
    "max_fix_cycles": 2,               # implement→review→fix cycles
    "max_code_reviewer_calls": 1,      # Task tool_use with code-reviewer agent
    "max_runtime_minutes_per_pr": 15.0,
    "max_notional_cost_per_pr": 6.00,
}


# ---------------------------------------------------------------------------
# Evidence collection
# ---------------------------------------------------------------------------

def get_runaway_evidence(conn: sqlite3.Connection, session_id: str) -> dict:
    """
    Collect raw evidence metrics for runaway detection.

    Returns:
      error_count              — total tool errors in session
      distinct_error_sigs      — count of distinct normalized error signatures
      last_file_change_ts      — ISO timestamp of last Edit/Write artifact, or None
      cost_since_last_change   — notional cost ($) of assistant events after last artifact
      events_since_last_change — assistant event count after last artifact
      total_session_cost       — total notional cost for session (assistant turns)
      distinct_files_changed   — count of distinct file_paths in artifacts table
      cost_per_file_changed    — total_session_cost / distinct_files_changed, or None
    """
    err_row = conn.execute(
        """
        SELECT COUNT(*) AS error_count,
               COUNT(DISTINCT error_sig) AS distinct_sigs
        FROM command_events
        WHERE session_id = ? AND is_error = 1
        """,
        (session_id,),
    ).fetchone()
    error_count = int(err_row["error_count"] or 0) if err_row else 0
    distinct_error_sigs = int(err_row["distinct_sigs"] or 0) if err_row else 0

    art_row = conn.execute(
        """
        SELECT MAX(timestamp) AS last_ts,
               COUNT(DISTINCT file_path) AS distinct_files
        FROM artifacts
        WHERE session_id = ?
        """,
        (session_id,),
    ).fetchone()
    last_file_change_ts: Optional[str] = art_row["last_ts"] if art_row else None
    distinct_files_changed = int(art_row["distinct_files"] or 0) if art_row else 0

    if last_file_change_ts:
        since_row = conn.execute(
            """
            SELECT COALESCE(SUM(notional_cost), 0.0) AS cost,
                   COUNT(*) AS event_count
            FROM events
            WHERE session_id = ?
              AND event_type = 'assistant'
              AND timestamp > ?
            """,
            (session_id, last_file_change_ts),
        ).fetchone()
    else:
        # No file changes at all: all assistant events count
        since_row = conn.execute(
            """
            SELECT COALESCE(SUM(notional_cost), 0.0) AS cost,
                   COUNT(*) AS event_count
            FROM events
            WHERE session_id = ?
              AND event_type = 'assistant'
            """,
            (session_id,),
        ).fetchone()
    cost_since_last_change = float(since_row["cost"] or 0.0) if since_row else 0.0
    events_since_last_change = int(since_row["event_count"] or 0) if since_row else 0

    total_row = conn.execute(
        """
        SELECT COALESCE(SUM(notional_cost), 0.0) AS total
        FROM events
        WHERE session_id = ?
          AND event_type = 'assistant'
        """,
        (session_id,),
    ).fetchone()
    total_session_cost = float(total_row["total"] or 0.0) if total_row else 0.0

    cost_per_file_changed: Optional[float] = (
        round(total_session_cost / distinct_files_changed, 6)
        if distinct_files_changed > 0
        else None
    )

    return {
        "error_count": error_count,
        "distinct_error_sigs": distinct_error_sigs,
        "last_file_change_ts": last_file_change_ts,
        "cost_since_last_change": round(cost_since_last_change, 6),
        "events_since_last_change": events_since_last_change,
        "total_session_cost": round(total_session_cost, 6),
        "distinct_files_changed": distinct_files_changed,
        "cost_per_file_changed": cost_per_file_changed,
    }


# ---------------------------------------------------------------------------
# Detection rules
# ---------------------------------------------------------------------------

def detect_runaway(conn: sqlite3.Connection, session_id: str) -> dict:
    """
    Classify session runaway status and return evidence + recommendation.

    Rules (evaluated in priority order):
      1. distinct_error_sigs ≥ 3 AND distinct_files_changed == 0 → critical stop
      2. cost_since_last_change ≥ $2 AND events_since_last_change ≥ 20 → warning

    Returns:
      {
          "session_id": str,
          "is_runaway": bool,
          "severity": "critical" | "warning" | None,
          "rule_triggered": str | None,
          "evidence": dict,
          "recommendation": str,
          "stop_recommended": bool,
      }
    """
    ev = get_runaway_evidence(conn, session_id)

    severity: Optional[str] = None
    rule_triggered: Optional[str] = None
    recommendation = "No runaway detected — session looks healthy."
    stop_recommended = False

    if ev["distinct_error_sigs"] >= ERROR_CRITICAL and ev["distinct_files_changed"] == 0:
        severity = "critical"
        rule_triggered = "repeated_errors_no_change"
        recommendation = (
            f"Stop — {ev['distinct_error_sigs']} distinct error types with no file changes. "
            "The session is likely stuck in an error loop. "
            "Save a handoff note, diagnose the root error, then start a fresh session."
        )
        stop_recommended = True

    elif (
        ev["cost_since_last_change"] >= COST_WARN
        and ev["events_since_last_change"] >= EVENTS_WARN
    ):
        severity = "warning"
        rule_triggered = "cost_since_change_high"
        recommendation = (
            f"Warning — ${ev['cost_since_last_change']:.2f} spent across "
            f"{ev['events_since_last_change']} events since the last file change. "
            "Consider stopping, reviewing what the session is doing, "
            "and running /compact or /clear if stuck."
        )

    return {
        "session_id": session_id,
        "is_runaway": severity is not None,
        "severity": severity,
        "rule_triggered": rule_triggered,
        "evidence": ev,
        "recommendation": recommendation,
        "stop_recommended": stop_recommended,
    }


# ---------------------------------------------------------------------------
# Loop budget counting (FR-006/FR-011)
# ---------------------------------------------------------------------------

def count_session_loops(conn: sqlite3.Connection, session_id: str) -> dict:
    """
    Count implement→review→fix loops for a session.

    code_reviewer_calls: Task tool_use rows where agent_name matches 'code-reviewer'.
    subagent_calls: all Task tool_use rows for the session.
    loop_count: equals code_reviewer_calls (each review pass = one loop).

    Returns:
        session_id, code_reviewer_calls, subagent_calls, loop_count
    """
    cr_row = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM command_events
        WHERE session_id = ?
          AND tool_name = 'Task'
          AND LOWER(COALESCE(agent_name, '')) LIKE '%code-reviewer%'
        """,
        (session_id,),
    ).fetchone()
    code_reviewer_calls = int(cr_row["cnt"] or 0) if cr_row else 0

    sub_row = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM command_events
        WHERE session_id = ? AND tool_name = 'Task'
        """,
        (session_id,),
    ).fetchone()
    subagent_calls = int(sub_row["cnt"] or 0) if sub_row else 0

    return {
        "session_id": session_id,
        "code_reviewer_calls": code_reviewer_calls,
        "subagent_calls": subagent_calls,
        "loop_count": code_reviewer_calls,
    }


def detect_loop_budget_violation(
    conn: sqlite3.Connection,
    session_id: str,
    runtime_minutes: Optional[float] = None,
    notional_cost: Optional[float] = None,
    thresholds: Optional[dict] = None,
) -> dict:
    """
    Check if a session exceeds any loop budget thresholds.

    Returns over_budget bool, violations list, loop_metrics, and thresholds used.
    """
    if thresholds is None:
        thresholds = LOOP_BUDGET_DEFAULTS.copy()

    loops = count_session_loops(conn, session_id)
    violations: list[dict] = []

    if loops["code_reviewer_calls"] > thresholds["max_code_reviewer_calls"]:
        violations.append({
            "threshold": "max_code_reviewer_calls",
            "limit": thresholds["max_code_reviewer_calls"],
            "actual": loops["code_reviewer_calls"],
        })

    if loops["loop_count"] > thresholds["max_fix_cycles"]:
        violations.append({
            "threshold": "max_fix_cycles",
            "limit": thresholds["max_fix_cycles"],
            "actual": loops["loop_count"],
        })

    if runtime_minutes is not None and runtime_minutes > thresholds["max_runtime_minutes_per_pr"]:
        violations.append({
            "threshold": "max_runtime_minutes_per_pr",
            "limit": thresholds["max_runtime_minutes_per_pr"],
            "actual": runtime_minutes,
        })

    if notional_cost is not None and notional_cost > thresholds["max_notional_cost_per_pr"]:
        violations.append({
            "threshold": "max_notional_cost_per_pr",
            "limit": thresholds["max_notional_cost_per_pr"],
            "actual": notional_cost,
        })

    return {
        "session_id": session_id,
        "over_budget": len(violations) > 0,
        "violations": violations,
        "loop_metrics": loops,
        "thresholds": thresholds,
    }


def populate_loop_count_for_run(conn: sqlite3.Connection, run_id: str) -> int:
    """
    Update pr_runs.loop_count for all PR rows in a run.

    Counts code-reviewer Task calls per session from command_events.
    Returns the number of pr_run rows updated.
    """
    pr_rows = conn.execute(
        "SELECT id, session_id FROM pr_runs WHERE run_id = ?",
        (run_id,),
    ).fetchall()

    updated = 0
    for pr in pr_rows:
        session_id = pr["session_id"]
        if not session_id:
            continue
        loops = count_session_loops(conn, session_id)
        conn.execute(
            "UPDATE pr_runs SET loop_count = ? WHERE id = ?",
            (loops["loop_count"], pr["id"]),
        )
        updated += 1

    return updated
