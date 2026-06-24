"""
Deterministic advisor rules engine.

Pure-function rules evaluate session/event metrics and return Recommendation
dicts.  No network calls; no LLM usage.  Persistence helpers accept a
sqlite3.Connection so callers control the transaction boundary.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Optional, TypedDict


class Recommendation(TypedDict):
    session_id: Optional[str]
    severity: str          # "info" | "warning" | "critical"
    type: str              # rule identifier
    message: str
    reason: str
    evidence: str          # JSON-encoded dict
    suggested_action: str
    estimated_benefit: str


# ---------------------------------------------------------------------------
# Rules — pure functions; take plain data, return Recommendation or None.
# ---------------------------------------------------------------------------

# Ordered largest-first so the first match is always the highest threshold.
_CONTEXT_THRESHOLDS: list[tuple[int, str, str]] = [
    (180_000, "critical", "context_too_large"),
    (150_000, "warning",  "context_approaching_limit"),
    (100_000, "info",     "context_large"),
    (50_000,  "info",     "context_growing"),
]


def rule_context_threshold(
    context_tokens: int,
    session_id: Optional[str] = None,
) -> Optional[Recommendation]:
    """Warn when context size approaches or exceeds safe thresholds (50k/100k/150k/180k)."""
    for threshold, severity, rec_type in _CONTEXT_THRESHOLDS:
        if context_tokens >= threshold:
            if severity == "critical":
                message = (
                    f"Context is critically large: {context_tokens:,} tokens (≥180k)"
                )
                suggested_action = (
                    "Run /clear after saving a handoff note, "
                    "or split this task into a new session"
                )
                estimated_benefit = (
                    "Avoid degraded model quality and high per-prompt costs above 180k tokens"
                )
            elif severity == "warning":
                message = (
                    f"Context is approaching the limit: {context_tokens:,} tokens (≥150k)"
                )
                suggested_action = (
                    "Run /compact to reduce context while preserving key history"
                )
                estimated_benefit = (
                    "Reduce per-prompt cost and avoid hitting the 180k threshold"
                )
            else:
                kilo = threshold // 1_000
                message = f"Context is growing: {context_tokens:,} tokens (≥{kilo}k)"
                suggested_action = (
                    "Monitor context growth; consider /compact before reaching 150k"
                )
                estimated_benefit = "Early awareness prevents costly runaway context growth"

            return Recommendation(
                session_id=session_id,
                severity=severity,
                type=rec_type,
                message=message,
                reason=(
                    f"Current context estimate ({context_tokens:,} tokens) "
                    f"exceeds the {threshold:,}-token threshold"
                ),
                evidence=json.dumps(
                    {"context_tokens": context_tokens, "threshold": threshold}
                ),
                suggested_action=suggested_action,
                estimated_benefit=estimated_benefit,
            )
    return None


def rule_high_cost_session(
    session_cost: float,
    session_id: Optional[str] = None,
    threshold_dollars: float = 2.0,
) -> Optional[Recommendation]:
    """Warn when a session's notional cost exceeds a threshold."""
    if session_cost >= threshold_dollars:
        return Recommendation(
            session_id=session_id,
            severity="warning",
            type="high_session_cost",
            message=(
                f"Session notional cost is ${session_cost:.2f} "
                f"(≥${threshold_dollars:.2f})"
            ),
            reason=(
                "High per-session cost may indicate runaway automation "
                "or unbounded subagent use"
            ),
            evidence=json.dumps(
                {"session_cost": session_cost, "threshold": threshold_dollars}
            ),
            suggested_action=(
                "Review what this session is doing; "
                "consider splitting tasks or running /compact"
            ),
            estimated_benefit="Avoid runaway spend; early action can cap session cost",
        )
    return None


def rule_high_subagent_fanout(
    fanout: int,
    session_id: Optional[str] = None,
    threshold: int = 6,
) -> Optional[Recommendation]:
    """Warn when a session spawns many concurrent subagents in one prompt."""
    if fanout >= threshold:
        return Recommendation(
            session_id=session_id,
            severity="warning",
            type="high_subagent_fanout",
            message=f"Subagent fan-out is {fanout} (≥{threshold})",
            reason=(
                "High fan-out multiplies token cost and can obscure attribution; "
                "a multiplier of 3× or more signals over-parallelisation"
            ),
            evidence=json.dumps({"fanout": fanout, "threshold": threshold}),
            suggested_action=(
                "Split the task into staged phases to reduce concurrent agent use"
            ),
            estimated_benefit=(
                "Reduce token multiplication and improve per-agent cost attribution"
            ),
        )
    return None


def evaluate_session(
    *,
    session_id: Optional[str] = None,
    peak_context_tokens: Optional[int] = None,
    session_cost: Optional[float] = None,
    max_subagent_fanout: Optional[int] = None,
) -> list[Recommendation]:
    """
    Run all available rules against session metrics.

    Inputs are keyword-only and optional so callers pass only what they have.
    Returns a list of Recommendation dicts (may be empty).
    """
    results: list[Recommendation] = []

    if peak_context_tokens is not None:
        rec = rule_context_threshold(peak_context_tokens, session_id=session_id)
        if rec:
            results.append(rec)

    if session_cost is not None:
        rec = rule_high_cost_session(session_cost, session_id=session_id)
        if rec:
            results.append(rec)

    if max_subagent_fanout is not None:
        rec = rule_high_subagent_fanout(max_subagent_fanout, session_id=session_id)
        if rec:
            results.append(rec)

    return results


# ---------------------------------------------------------------------------
# Persistence helpers — all accept an open sqlite3.Connection
# ---------------------------------------------------------------------------

def save_recommendation(conn: sqlite3.Connection, rec: Recommendation) -> int:
    """Insert a recommendation row; returns the new row id."""
    now = datetime.now(timezone.utc).isoformat()
    cursor = conn.execute(
        """
        INSERT INTO recommendations (
            session_id, created_at, severity, type, message, reason,
            evidence, suggested_action, estimated_benefit, acknowledged
        ) VALUES (
            :session_id, :created_at, :severity, :type, :message, :reason,
            :evidence, :suggested_action, :estimated_benefit, 0
        )
        """,
        {**rec, "created_at": now},
    )
    return cursor.lastrowid  # type: ignore[return-value]


def get_recommendations(
    conn: sqlite3.Connection,
    session_id: Optional[str] = None,
    include_acknowledged: bool = False,
) -> list[dict]:
    """Return recommendations newest-first, optionally filtered by session."""
    where_clauses: list[str] = []
    params: list = []

    if session_id is not None:
        where_clauses.append("session_id = ?")
        params.append(session_id)

    if not include_acknowledged:
        where_clauses.append("acknowledged = 0")

    where = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    rows = conn.execute(
        f"SELECT * FROM recommendations {where} ORDER BY created_at DESC, id DESC",
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def acknowledge_recommendation(conn: sqlite3.Connection, rec_id: int) -> bool:
    """Mark a recommendation as acknowledged. Returns True if a row was updated."""
    cursor = conn.execute(
        "UPDATE recommendations SET acknowledged = 1 WHERE id = ?",
        (rec_id,),
    )
    return cursor.rowcount > 0
