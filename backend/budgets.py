"""
C11 — Budget Guardrails (advice-only, CTA-017).

Pure computation: evaluate budget rules against current spend and emit
advisor recommendations when a soft cap is crossed.

PR7 adds FR-006/FR-011 run-level budget evaluation: maps automation_run
budget rules to a specific runs row, computes warn_at_percent 75 /
stop_at_percent 100 status, identifies which PR crossed the threshold,
and writes a machine-readable stop report under .orchestrator/outputs/.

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

# Run-level budget thresholds (FR-006/FR-011)
WARN_AT_PCT = 75.0
STOP_AT_PCT = 100.0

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


# ---------------------------------------------------------------------------
# Run-level budget evaluation (FR-006/FR-011, PR7)
# ---------------------------------------------------------------------------

def _find_automation_run_cap(
    conn: sqlite3.Connection,
    repo: Optional[str],
) -> Optional[float]:
    """
    Find the best-matching automation_run budget cap for a repo.
    Prefers a rule with matching scope_value; falls back to global (scope_value IS NULL).
    """
    if repo:
        row = conn.execute(
            """
            SELECT cap_dollars FROM budget_rules
            WHERE scope_type = ? AND scope_value = ? AND enabled = 1
            LIMIT 1
            """,
            (SCOPE_AUTOMATION_RUN, repo),
        ).fetchone()
        if row:
            return float(row["cap_dollars"])
    row = conn.execute(
        """
        SELECT cap_dollars FROM budget_rules
        WHERE scope_type = ? AND scope_value IS NULL AND enabled = 1
        LIMIT 1
        """,
        (SCOPE_AUTOMATION_RUN,),
    ).fetchone()
    return float(row["cap_dollars"]) if row else None


def evaluate_run_budget(
    conn: sqlite3.Connection,
    run_id: str,
    cap_dollars: Optional[float] = None,
    orchestrator_dir=None,
) -> dict:
    """
    Evaluate budget status for a specific orchestration run.

    cap_dollars: explicit cap override; if None, looked up from automation_run
                 budget rules matching the run's repo.
    orchestrator_dir: if provided, writes a machine-readable stop report (JSON)
                      there when the warn threshold (>=75%) is crossed.

    Returns:
        run_id, pct_used, warn (>=75%), stop (>=100%), over_budget,
        crossing_pr_number (first PR to cross warn threshold), cap_dollars,
        current_spend, stop_report_path.

    ClaudeTokenAdvisor advises only — it cannot stop a live run.
    Notional spend values are estimates.
    """
    run_row = conn.execute(
        "SELECT * FROM runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    if run_row is None:
        return {
            "run_id": run_id,
            "error": "run not found",
            "pct_used": 0.0,
            "warn": False,
            "stop": False,
            "over_budget": False,
            "crossing_pr_number": None,
            "cap_dollars": None,
            "current_spend": 0.0,
            "stop_report_path": None,
        }

    run = dict(run_row)

    if cap_dollars is None:
        cap_dollars = _find_automation_run_cap(conn, run.get("repo"))

    pr_rows = conn.execute(
        """
        SELECT pr_number, notional_cost
        FROM pr_runs WHERE run_id = ? ORDER BY pr_number ASC
        """,
        (run_id,),
    ).fetchall()

    current_spend = sum(float(r["notional_cost"] or 0.0) for r in pr_rows)

    if cap_dollars is None or cap_dollars <= 0:
        return {
            "run_id": run_id,
            "pct_used": 0.0,
            "warn": False,
            "stop": False,
            "over_budget": False,
            "crossing_pr_number": None,
            "cap_dollars": cap_dollars,
            "current_spend": round(current_spend, 6),
            "stop_report_path": None,
            "note": (
                "No automation_run budget rule configured. "
                "ClaudeTokenAdvisor advises only — it cannot stop a live run."
            ),
        }

    pct_used = round(current_spend / cap_dollars * 100.0, 1)
    warn = pct_used >= WARN_AT_PCT
    stop = pct_used >= STOP_AT_PCT
    over_budget = current_spend >= cap_dollars

    # Find first PR where cumulative cost crosses the warn threshold
    crossing_pr_number: Optional[int] = None
    cumulative = 0.0
    warn_threshold = cap_dollars * WARN_AT_PCT / 100.0
    for pr in pr_rows:
        cumulative += float(pr["notional_cost"] or 0.0)
        if cumulative >= warn_threshold:
            crossing_pr_number = int(pr["pr_number"])
            break

    # Write stop report to orchestrator_dir when warn/stop triggered
    stop_report_path: Optional[str] = None
    if warn and orchestrator_dir is not None:
        from pathlib import Path  # noqa: PLC0415

        orch = Path(orchestrator_dir)
        orch.mkdir(parents=True, exist_ok=True)
        report = {
            "run_id": run_id,
            "pct_used": pct_used,
            "warn": warn,
            "stop": stop,
            "over_budget": over_budget,
            "crossing_pr_number": crossing_pr_number,
            "cap_dollars": cap_dollars,
            "current_spend": round(current_spend, 6),
            "advisory": (
                "ClaudeTokenAdvisor advises only — it cannot stop a live Claude Code run. "
                "To enforce budget limits, add instructions to CLAUDE.md or Claude Code settings."
            ),
            "resume_strategy": (
                f"Run has used {pct_used:.1f}% of the ${cap_dollars:.2f} notional budget. "
                + (
                    f"PR {crossing_pr_number} was the first to cross the "
                    f"{WARN_AT_PCT:.0f}% warning threshold. "
                    if crossing_pr_number is not None else ""
                )
                + "Consider pausing, reviewing expensive PRs, and restarting with a "
                "tighter scope or lower-cost model."
            ),
        }
        report_name = f"run_{run_id[:16]}_stop_report.json"
        report_file = orch / report_name
        report_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
        stop_report_path = str(report_file)

    return {
        "run_id": run_id,
        "pct_used": pct_used,
        "warn": warn,
        "stop": stop,
        "over_budget": over_budget,
        "crossing_pr_number": crossing_pr_number,
        "cap_dollars": cap_dollars,
        "current_spend": round(current_spend, 6),
        "stop_report_path": stop_report_path,
        "note": (
            "ClaudeTokenAdvisor advises only — it cannot stop a live Claude Code run. "
            "Notional spend values are estimates."
        ),
    }
