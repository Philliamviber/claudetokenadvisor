"""
CSV export of windows / sessions / prompts and advisor scopes.
"""
import csv
import io
import logging
from .db import get_conn

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Column definitions
# ---------------------------------------------------------------------------

_WINDOWS_COLS = [
    "window_id", "start_time", "end_time",
    "total_input_tokens", "total_output_tokens", "total_cache_read_tokens",
    "total_cache_write_5m_tokens", "total_cache_write_1h_tokens",
    "notional_cost", "prompt_count",
]

_SESSIONS_COLS = [
    "session_id", "file_path", "cwd", "git_branch", "start_time", "end_time",
    "event_count", "total_input_tokens", "total_output_tokens",
    "total_cache_read_tokens", "total_cache_write_5m_tokens",
    "total_cache_write_1h_tokens", "notional_cost",
]

_PROMPTS_COLS = [
    "prompt_uuid", "session_id", "window_id", "timestamp", "model",
    "total_input_tokens", "total_output_tokens", "total_cache_read_tokens",
    "total_cache_write_5m_tokens", "total_cache_write_1h_tokens",
    "subagent_input_tokens", "subagent_output_tokens",
    "notional_cost", "review_score",
]


def export_windows_csv() -> str:
    """Return CSV string of all windows."""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM windows ORDER BY start_time DESC"
        ).fetchall()
        return _to_csv(_WINDOWS_COLS, [dict(r) for r in rows])
    finally:
        conn.close()


def export_sessions_csv() -> str:
    """Return CSV string of all sessions."""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM sessions ORDER BY start_time DESC"
        ).fetchall()
        return _to_csv(_SESSIONS_COLS, [dict(r) for r in rows])
    finally:
        conn.close()


def export_prompts_csv(window_id: str | None = None, session_id: str | None = None) -> str:
    """Return CSV string of prompts, optionally filtered."""
    conn = get_conn()
    try:
        query = """
            SELECT p.*, r.score AS review_score
            FROM prompts p
            LEFT JOIN reviews r ON r.prompt_uuid = p.prompt_uuid
        """
        params: list = []
        conditions = []
        if window_id:
            conditions.append("p.window_id = ?")
            params.append(window_id)
        if session_id:
            conditions.append("p.session_id = ?")
            params.append(session_id)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY p.timestamp DESC"
        rows = conn.execute(query, params).fetchall()
        return _to_csv(_PROMPTS_COLS, [dict(r) for r in rows])
    finally:
        conn.close()


# Advisor scope columns
_COST_BY_REPO_COLS = ["repo_name", "session_count", "total_cost", "total_tokens"]
_COST_BY_BRANCH_COLS = ["git_branch", "session_count", "total_cost", "total_tokens"]
_COST_BY_TASK_COLS = ["task_type", "session_count", "total_cost", "total_tokens"]
_RECOMMENDATIONS_COLS = [
    "id", "session_id", "created_at", "severity", "type",
    "message", "reason", "evidence", "suggested_action",
    "estimated_benefit", "acknowledged",
]
_RISK_HISTORY_COLS = [
    "id", "session_id", "created_at", "severity", "message",
    "reason", "evidence", "suggested_action", "acknowledged",
]


def export_cost_by_repo_csv(days: int = 7) -> str:
    """Return CSV of cost ranked by repo for the last {days} days."""
    from .classify import get_cost_by_repo  # noqa: PLC0415
    conn = get_conn()
    try:
        rows = get_cost_by_repo(conn, days=days)
        return _to_csv(_COST_BY_REPO_COLS, rows)
    finally:
        conn.close()


def export_cost_by_branch_csv(days: int = 7) -> str:
    """Return CSV of cost ranked by git branch for the last {days} days."""
    from .classify import get_cost_by_branch  # noqa: PLC0415
    conn = get_conn()
    try:
        rows = get_cost_by_branch(conn, days=days)
        return _to_csv(_COST_BY_BRANCH_COLS, rows)
    finally:
        conn.close()


def export_cost_by_task_csv(days: int = 7) -> str:
    """Return CSV of cost ranked by task type for the last {days} days."""
    from .classify import get_cost_by_task  # noqa: PLC0415
    conn = get_conn()
    try:
        rows = get_cost_by_task(conn, days=days)
        return _to_csv(_COST_BY_TASK_COLS, rows)
    finally:
        conn.close()


def export_recommendations_csv() -> str:
    """Return CSV of all advisor recommendations (newest first)."""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM recommendations ORDER BY created_at DESC"
        ).fetchall()
        return _to_csv(_RECOMMENDATIONS_COLS, [dict(r) for r in rows])
    finally:
        conn.close()


def export_risk_history_csv() -> str:
    """Return CSV of session risk score recommendations (newest first)."""
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT id, session_id, created_at, severity, message,
                   reason, evidence, suggested_action, acknowledged
            FROM recommendations
            WHERE type = 'session_risk_score'
            ORDER BY created_at DESC
            """
        ).fetchall()
        return _to_csv(_RISK_HISTORY_COLS, [dict(r) for r in rows])
    finally:
        conn.close()


def _to_csv(columns: list[str], rows: list[dict]) -> str:
    """Convert a list of dicts to a CSV string using the given column order."""
    output = io.StringIO()
    writer = csv.DictWriter(
        output,
        fieldnames=columns,
        extrasaction="ignore",
        lineterminator="\r\n",
    )
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()
