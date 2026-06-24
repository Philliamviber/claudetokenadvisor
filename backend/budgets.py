"""
C11 — Budget Guardrails (advice-only, CTA-017).

Pure computation: evaluate budget rules against current spend and emit
advisor recommendations when a soft cap is crossed.

IMPORTANT: ClaudeTokenAdvisor advises only — it cannot enforce a stop on a
live Claude Code run. Stop-condition text is advice for users to wire into
CLAUDE.md or Claude Code settings.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone, timedelta
from typing import Optional

from .advisor import Recommendation


SCOPE_SESSION        = "session"
SCOPE_REPO_DAILY     = "repo_daily"
SCOPE_REPO_WEEKLY    = "repo_weekly"
SCOPE_AUTOMATION_RUN = "automation_run"

VALID_SCOPE_TYPES: frozenset[str] = frozenset({
    SCOPE_SESSION, SCOPE_REPO_DAILY, SCOPE_REPO_WEEKLY, SCOPE_AUTOMATION_RUN
})

# Current spend >= cap * this → critical (not just warning)
_CRITICAL_MULTIPLIER = 1.5


def compute_budget_status(cap_dollars: float, current_spend: float) -> dict:
    """
    Compute budget status for a single rule given its cap and the current spend.

    Returns:
        current_spend, cap_dollars, remaining, pct_used (0–100+), over_budget.
    All values are notional estimates — never authoritative account data.
    """
    remaining = max(0.0, cap_dollars - current_spend)
    pct_used = round((current_spend / cap_dollars * 100.0) if cap_dollars > 0 else 0.0, 1)
    return {
        "current_spend": round(current_spend, 6),
        "cap_dollars": cap_dollars,
        "remaining": round(remaining, 6),
        "pct_used": pct_used,
        "over_budget": current_spend >= cap_dollars,
    }


def _stop_condition_text(scope_type: str, cap_dollars: float) -> str:
    """
    Return the stop-condition advisory text for a given scope type.

    This is advice the user can wire into CLAUDE.md or Claude Code settings.
    This app cannot enforce a live stop — it only advises.
    """
    templates: dict[str, str] = {
        SCOPE_SESSION: (
            f"To enforce this limit, add to CLAUDE.md: "
            f"'Stop and ask for confirmation when session notional cost exceeds "
            f"${cap_dollars:.2f} USD.' "
            "Note: ClaudeTokenAdvisor advises only — "
            "it cannot stop a live Claude Code run."
        ),
        SCOPE_REPO_DAILY: (
            f"To enforce this limit, add to CLAUDE.md: "
            f"'Stop when daily notional cost for this repo exceeds "
            f"${cap_dollars:.2f} USD.' "
            "Note: ClaudeTokenAdvisor advises only — "
            "it cannot stop a live Claude Code run."
        ),
        SCOPE_REPO_WEEKLY: (
            f"To enforce this limit, add to CLAUDE.md: "
            f"'Stop when weekly notional cost for this repo exceeds "
            f"${cap_dollars:.2f} USD.' "
            "Note: ClaudeTokenAdvisor advises only — "
            "it cannot stop a live Claude Code run."
        ),
        SCOPE_AUTOMATION_RUN: (
            f"To enforce this limit, add to CLAUDE.md: "
            f"'Stop when automation run cost exceeds "
            f"${cap_dollars:.2f} USD.' "
            "Note: ClaudeTokenAdvisor advises only — "
            "it cannot stop a live Claude Code run."
        ),
    }
    return templates.get(
        scope_type,
        "Note: ClaudeTokenAdvisor advises only — "
        "it cannot stop a live Claude Code run.",
    )


def rule_budget_cap(
    *,
    rule_id: int,
    scope_type: str,
    scope_value: Optional[str],
    cap_dollars: float,
    label: Optional[str],
    current_spend: float,
    session_id: Optional[str] = None,
) -> Optional[Recommendation]:
    """
    Emit a budget cap recommendation when current_spend >= cap_dollars.
    Returns None when under budget (no recommendation needed).

    Severity: warning at cap; critical at 1.5× cap.
    Type is unique per rule: 'budget_cap_{rule_id}' — the feed dedupes to
    exactly one active item per rule crossing (by (session_id, type) within window).
    """
    if current_spend < cap_dollars:
        return None

    scope_label = scope_value or "global"
    display_label = label or f"{scope_type}/{scope_label}"
    status = compute_budget_status(cap_dollars, current_spend)
    severity = (
        "critical"
        if current_spend >= cap_dollars * _CRITICAL_MULTIPLIER
        else "warning"
    )

    return Recommendation(
        session_id=session_id,
        severity=severity,
        type=f"budget_cap_{rule_id}",
        message=(
            f"Budget cap crossed: {display_label} — "
            f"${current_spend:.4f} notional (cap ${cap_dollars:.4f})"
        ),
        reason=(
            f"Notional spend for '{display_label}' is ${current_spend:.4f}, "
            f"exceeding the ${cap_dollars:.4f} soft cap "
            f"({status['pct_used']:.0f}% used). "
            "Notional values are estimates — ClaudeTokenAdvisor advises only."
        ),
        evidence=json.dumps({
            "rule_id": rule_id,
            "scope_type": scope_type,
            "scope_value": scope_value,
            "label": label,
            **status,
        }),
        suggested_action=_stop_condition_text(scope_type, cap_dollars),
        estimated_benefit=(
            f"Staying under ${cap_dollars:.4f} per "
            f"{scope_type.replace('_', ' ')} avoids runaway notional spend."
        ),
    )


def get_current_spend(
    conn: sqlite3.Connection,
    scope_type: str,
    scope_value: Optional[str],
) -> float:
    """
    Query the DB for the current notional spend matching a rule's scope.

    - session:        total cost for the given session_id (scope_value required)
    - repo_daily:     last 24h cost for the given repo_name; all repos if scope_value is None
    - repo_weekly:    last 7d cost for the given repo_name; all repos if scope_value is None
    - automation_run: last 5h cost (approximates one Claude Code rate-limit window);
                      filtered by repo_name if scope_value is set
    """
    now = datetime.now(timezone.utc)

    if scope_type == SCOPE_SESSION:
        if not scope_value:
            return 0.0
        row = conn.execute(
            "SELECT COALESCE(SUM(notional_cost), 0.0) AS total FROM events WHERE session_id = ?",
            (scope_value,),
        ).fetchone()
        return float(row["total"])

    cutoff_map: dict[str, str] = {
        SCOPE_REPO_DAILY:     (now - timedelta(days=1)).isoformat(),
        SCOPE_REPO_WEEKLY:    (now - timedelta(days=7)).isoformat(),
        SCOPE_AUTOMATION_RUN: (now - timedelta(hours=5)).isoformat(),
    }
    cutoff = cutoff_map.get(scope_type)
    if cutoff is None:
        return 0.0

    params: list = [cutoff]
    query = (
        "SELECT COALESCE(SUM(notional_cost), 0.0) AS total "
        "FROM events WHERE timestamp >= ?"
    )
    if scope_value:
        query += " AND repo_name = ?"
        params.append(scope_value)
    row = conn.execute(query, params).fetchone()
    return float(row["total"])


def evaluate_budget_rules(
    conn: sqlite3.Connection,
    emit_recommendations: bool = True,
) -> list[dict]:
    """
    Evaluate all enabled budget rules against current spend.

    Returns a list of status dicts (one per rule). If emit_recommendations=True,
    persists a Recommendation for each rule that is over budget.
    Caller is responsible for calling conn.commit().
    """
    from .advisor import save_recommendation  # noqa: PLC0415

    rules = conn.execute(
        "SELECT * FROM budget_rules WHERE enabled = 1 ORDER BY id"
    ).fetchall()

    results: list[dict] = []
    for rule in rules:
        r = dict(rule)
        current_spend = get_current_spend(conn, r["scope_type"], r.get("scope_value"))
        status = compute_budget_status(r["cap_dollars"], current_spend)

        # For session-scoped rules pass scope_value as session_id in the recommendation
        rec_session_id: Optional[str] = (
            r.get("scope_value") if r["scope_type"] == SCOPE_SESSION else None
        )

        rec = rule_budget_cap(
            rule_id=r["id"],
            scope_type=r["scope_type"],
            scope_value=r.get("scope_value"),
            cap_dollars=r["cap_dollars"],
            label=r.get("label"),
            current_spend=current_spend,
            session_id=rec_session_id,
        )

        if rec and emit_recommendations:
            save_recommendation(conn, rec)

        results.append({
            "rule": r,
            "status": status,
            "recommendation_emitted": rec is not None,
        })

    return results
