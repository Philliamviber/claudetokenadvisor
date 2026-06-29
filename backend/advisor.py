"""
Deterministic advisor rules engine.

Pure-function rules evaluate session/event metrics and return Recommendation
dicts.  No network calls; no LLM usage.  Persistence helpers accept a
sqlite3.Connection so callers control the transaction boundary.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone, timedelta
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


def get_feed(
    conn: sqlite3.Connection,
    session_id: Optional[str] = None,
    window_hours: int = 24,
    include_acknowledged: bool = False,
) -> list[dict]:
    """
    Return the recommendation feed: newest/most-severe first, deduped by (session_id, type).

    Dedup: for each (session_id, type) pair only the row with the highest id (most recent)
    within the time window is a candidate.  If that row is acknowledged it is hidden unless
    include_acknowledged=True.

    window_hours=0 disables the time filter (return all time).
    """
    params: list = []
    time_filter = ""
    if window_hours > 0:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=window_hours)).isoformat()
        time_filter = "AND created_at >= ?"  # unqualified: r alias not in scope inside CTE
        params.append(cutoff)

    session_filter = ""
    if session_id is not None:
        session_filter = "AND r.session_id = ?"
        params.append(session_id)

    ack_filter = "" if include_acknowledged else "AND r.acknowledged = 0"

    # CTE: per (session_id, type) keep only the latest row within the window.
    # COALESCE(session_id, '') so NULL session_ids group together correctly.
    query = f"""
        WITH latest AS (
            SELECT
                COALESCE(session_id, '') AS sess_key,
                type,
                MAX(id) AS max_id
            FROM recommendations
            WHERE 1=1 {time_filter}
            GROUP BY COALESCE(session_id, ''), type
        )
        SELECT r.*
        FROM recommendations r
        JOIN latest l ON r.id = l.max_id
        WHERE 1=1 {ack_filter} {session_filter}
        ORDER BY
            CASE r.severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END ASC,
            r.created_at DESC,
            r.id DESC
    """
    rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# C3 — Context Bloat Tracker
# ---------------------------------------------------------------------------

CONTEXT_BANDS: list[int] = [50_000, 100_000, 150_000, 180_000]


def compute_context_series(events: list[dict]) -> dict:
    """
    Compute context-size-over-time series from a list of event dicts.

    Each dict should have keys: timestamp (str), context_tokens_estimate (int|None),
    notional_cost (float|None).  Events without a context_tokens_estimate are skipped.

    Returns:
        {
            "series": [{"timestamp": str, "context_tokens": int, "notional_cost": float|None}],
            "band_crossings": {50000: str|None, 100000: ..., 150000: ..., 180000: ...},
            "cost_growth_ratio": float|None,
            "peak_context_tokens": int|None,
            "current_context_tokens": int|None,
        }
    Note: context_tokens_estimate is an estimate (input + cache tokens); true context
    includes system prompt and tools which are not visible in JSONL transcripts.
    """
    valid = sorted(
        [e for e in events if e.get("context_tokens_estimate") is not None],
        key=lambda e: e.get("timestamp") or "",
    )

    series = [
        {
            "timestamp": e["timestamp"],
            "context_tokens": e["context_tokens_estimate"],
            "notional_cost": e.get("notional_cost"),
        }
        for e in valid
    ]

    # First timestamp where context_tokens >= each band
    band_crossings: dict[int, Optional[str]] = {}
    for band in CONTEXT_BANDS:
        band_crossings[band] = next(
            (pt["timestamp"] for pt in series if pt["context_tokens"] >= band),
            None,
        )

    # Cost-growth ratio: compare first-half mean vs last-half mean of non-None costs.
    # Requires ≥2 data points with non-zero first half mean.
    cost_growth_ratio: Optional[float] = None
    cost_series = [pt["notional_cost"] for pt in series if pt.get("notional_cost") is not None]
    n = len(cost_series)
    if n >= 2:
        mid = n // 2
        first_mean = sum(cost_series[:mid]) / mid
        last_mean = sum(cost_series[n - mid:]) / mid
        if first_mean > 0:
            cost_growth_ratio = round(last_mean / first_mean, 2)

    peak = max((pt["context_tokens"] for pt in series), default=None)
    current = series[-1]["context_tokens"] if series else None

    return {
        "series": series,
        "band_crossings": band_crossings,
        "cost_growth_ratio": cost_growth_ratio,
        "peak_context_tokens": peak,
        "current_context_tokens": current,
    }


# ---------------------------------------------------------------------------
# C4 — Compact / Clear / Split verdict engine
# ---------------------------------------------------------------------------

_BRANCH_TYPE_MAP: dict[str, str] = {
    "fix": "debugging",
    "bug": "debugging",
    "bugfix": "debugging",
    "hotfix": "debugging",
    "feat": "implementation",
    "feature": "implementation",
    "add": "implementation",
    "impl": "implementation",
    "refactor": "implementation",
    "perf": "implementation",
    "docs": "documentation",
    "doc": "documentation",
    "test": "testing",
    "tests": "testing",
    "chore": "automation",
    "ci": "automation",
    "release": "release",
    "sec": "security_review",
    "security": "security_review",
}

_HIGH_CONTEXT_FOR_CLEAR = 100_000  # threshold for "high context" in the clear/change rule


def _infer_task_type(branch: str) -> str:
    """Map a git branch name to a task type using the prefix heuristic."""
    if not branch:
        return "unknown"
    prefix = branch.split("/")[0].lower()
    return _BRANCH_TYPE_MAP.get(prefix, "unknown")


def rule_compact(
    peak_context_tokens: int,
    session_id: Optional[str] = None,
) -> Optional[Recommendation]:
    """Emit Compact verdict if 150k ≤ peak < 180k (task assumed active)."""
    if 150_000 <= peak_context_tokens < 180_000:
        return Recommendation(
            session_id=session_id,
            severity="warning",
            type="compact_recommended",
            message=(
                f"Compact recommended: context is {peak_context_tokens:,} tokens (≥150k)"
            ),
            reason="Long context grows cost per prompt and risks degraded model quality",
            evidence=json.dumps(
                {"peak_context_tokens": peak_context_tokens, "threshold": 150_000}
            ),
            suggested_action=(
                "Run /compact to compress context while preserving key history"
            ),
            estimated_benefit="Reduce per-prompt cost; restore model focus",
        )
    return None


def rule_clear_too_large(
    peak_context_tokens: int,
    session_id: Optional[str] = None,
) -> Optional[Recommendation]:
    """Emit Clear verdict if peak ≥ 180k (context too large even for compact)."""
    if peak_context_tokens >= 180_000:
        return Recommendation(
            session_id=session_id,
            severity="critical",
            type="clear_recommended",
            message=(
                f"Clear recommended: context is {peak_context_tokens:,} tokens (≥180k)"
            ),
            reason=(
                "Context exceeds 180k tokens — quality degrades and compact may not recover enough"
            ),
            evidence=json.dumps(
                {"peak_context_tokens": peak_context_tokens, "threshold": 180_000}
            ),
            suggested_action=(
                "Save a handoff note, then run /clear to start a fresh session; "
                "or split this task into a new session"
            ),
            estimated_benefit=(
                "Restore model quality and avoid very high per-prompt costs above 180k tokens"
            ),
        )
    return None


def rule_clear_on_context_change(
    peak_context_tokens: int,
    repo_names: list[str],
    branches: list[str],
    session_id: Optional[str] = None,
) -> Optional[Recommendation]:
    """
    Emit Clear verdict if repo or branch changed within a session under high context (≥100k).

    Multiple distinct repo_names or branches indicates the user switched work context
    without clearing, leaving stale context active.
    """
    if peak_context_tokens < _HIGH_CONTEXT_FOR_CLEAR:
        return None

    unique_repos = {r for r in repo_names if r}
    unique_branches = {b for b in branches if b}
    changed = len(unique_repos) > 1 or len(unique_branches) > 1
    if not changed:
        return None

    parts = []
    if len(unique_repos) > 1:
        parts.append(f"repo changed ({', '.join(sorted(unique_repos))})")
    if len(unique_branches) > 1:
        parts.append(f"branch changed ({', '.join(sorted(unique_branches))})")

    return Recommendation(
        session_id=session_id,
        severity="warning",
        type="clear_on_context_change",
        message="Clear recommended: work context changed while context is high",
        reason="; ".join(parts),
        evidence=json.dumps(
            {
                "peak_context_tokens": peak_context_tokens,
                "repos": sorted(unique_repos),
                "branches": sorted(unique_branches),
            }
        ),
        suggested_action=(
            "Save a handoff note, then run /clear to start fresh in the new context"
        ),
        estimated_benefit=(
            "Avoid confusion from stale context when switching repos or branches"
        ),
    )


def rule_split_on_task_types(
    branches: list[str],
    session_id: Optional[str] = None,
    min_task_types: int = 3,
) -> Optional[Recommendation]:
    """
    Emit Split verdict if the session spans ≥3 inferred task types.

    Task types are inferred from branch prefixes (fix/, feat/, docs/, test/, …).
    Branches that map to 'unknown' are excluded from the count so a single unclassified
    branch doesn't block the rule.
    """
    task_types = {_infer_task_type(b) for b in branches if b}
    task_types.discard("unknown")

    if len(task_types) >= min_task_types:
        return Recommendation(
            session_id=session_id,
            severity="info",
            type="split_recommended",
            message=(
                f"Split recommended: session spans {len(task_types)} task types"
            ),
            reason=(
                f"Mixed task types ({', '.join(sorted(task_types))}) in one session "
                "inflate context and make history harder to follow"
            ),
            evidence=json.dumps(
                {
                    "task_types": sorted(task_types),
                    "branches": sorted({b for b in branches if b}),
                    "min_task_types": min_task_types,
                }
            ),
            suggested_action=(
                "Split into separate focused sessions — one per task type "
                "(e.g. implementation, then testing, then docs)"
            ),
            estimated_benefit=(
                "Leaner context per task; easier to compact, resume, and review"
            ),
        )
    return None


# ---------------------------------------------------------------------------
# C2 — Session Risk Score rule (wraps risk.py, emits to the feed)
# ---------------------------------------------------------------------------

def rule_session_risk(
    *,
    session_id: Optional[str] = None,
    peak_context_tokens: Optional[int] = None,
    max_subagent_fanout: Optional[int] = None,
    weekly_pct: Optional[float] = None,
    repeated_errors: Optional[int] = None,
    cost_since_last_change: Optional[float] = None,
) -> Optional[Recommendation]:
    """
    C2 — Emit an advisor recommendation when session risk is Medium or above.

    Returns None for Low risk (score < 25).
    Uses risk.compute_session_risk() for the weighted score.
    PR17 adds repeated_errors (20) and cost_since_last_change (15) factors.
    Distinct from AI prompt_score.
    """
    from .risk import compute_session_risk  # noqa: PLC0415

    result = compute_session_risk(
        session_id=session_id,
        peak_context_tokens=peak_context_tokens,
        max_subagent_fanout=max_subagent_fanout,
        weekly_pct=weekly_pct,
        repeated_errors=repeated_errors,
        cost_since_last_change=cost_since_last_change,
    )
    level = result["level"]

    if level == "low":
        return None

    severity = "critical" if level == "critical" else "warning"
    score = result["score"]

    # Top two available contributing factors for the reason text
    top_factors = [
        f for f in result["factors"] if f["available"] and f["contribution"] > 0
    ][:2]
    reason_parts = [
        f"{f['name']} contributes {f['contribution']}/{f['weight']}"
        for f in top_factors
    ]
    reason = (
        f"Session risk score is {score}/100 ({level})."
        + (" " + "; ".join(reason_parts) if reason_parts else "")
        + (" [partial signals — error/cost factors active in PR17]"
           if result["partial_signals"] else "")
    )

    return Recommendation(
        session_id=session_id,
        severity=severity,
        type="session_risk_score",
        message=result["recommendation"],
        reason=reason,
        evidence=json.dumps({
            "score": score,
            "level": level,
            "partial_signals": result["partial_signals"],
            "factors": result["factors"],
        }),
        suggested_action=result["recommendation"],
        estimated_benefit=(
            "Reducing risk factors (context, fan-out, weekly burn) improves "
            "session efficiency and prevents runaway cost."
        ),
    )


def rule_loop_budget(
    *,
    session_id: Optional[str] = None,
    loop_count: int = 0,
    code_reviewer_calls: int = 0,
    runtime_minutes: Optional[float] = None,
    notional_cost: Optional[float] = None,
    thresholds: Optional[dict] = None,
) -> Optional[Recommendation]:
    """
    FR-006/FR-011 — Flag a PR/session exceeding the implement→review→fix loop budget.

    Checks: max_fix_cycles, max_code_reviewer_calls,
    max_runtime_minutes_per_pr, max_notional_cost_per_pr.
    Returns None when all metrics are within budget.
    ClaudeTokenAdvisor advises only — it cannot stop a live run.
    """
    from .runaway import LOOP_BUDGET_DEFAULTS  # noqa: PLC0415

    if thresholds is None:
        thresholds = LOOP_BUDGET_DEFAULTS

    violations: list[str] = []

    if code_reviewer_calls > thresholds["max_code_reviewer_calls"]:
        violations.append(
            f"code_reviewer_calls={code_reviewer_calls} > "
            f"max={thresholds['max_code_reviewer_calls']}"
        )

    if loop_count > thresholds["max_fix_cycles"]:
        violations.append(
            f"loop_count={loop_count} > max_fix_cycles={thresholds['max_fix_cycles']}"
        )

    if runtime_minutes is not None and runtime_minutes > thresholds["max_runtime_minutes_per_pr"]:
        violations.append(
            f"runtime={runtime_minutes:.1f}m > "
            f"max={thresholds['max_runtime_minutes_per_pr']}m"
        )

    if notional_cost is not None and notional_cost > thresholds["max_notional_cost_per_pr"]:
        violations.append(
            f"cost=${notional_cost:.4f} > "
            f"max=${thresholds['max_notional_cost_per_pr']:.2f}"
        )

    if not violations:
        return None

    severity = "critical" if len(violations) >= 2 else "warning"
    violation_str = "; ".join(violations)

    return Recommendation(
        session_id=session_id,
        severity=severity,
        type="loop_budget_exceeded",
        message=f"Loop budget exceeded: {violation_str}",
        reason=(
            f"Session exceeds configured loop budget thresholds. "
            f"Violations: {violation_str}. "
            "Notional values are estimates."
        ),
        evidence=json.dumps({
            "loop_count": loop_count,
            "code_reviewer_calls": code_reviewer_calls,
            "runtime_minutes": runtime_minutes,
            "notional_cost": notional_cost,
            "thresholds": thresholds,
            "violations": violations,
        }),
        suggested_action=(
            "Review the session to reduce implement→review→fix cycles. "
            "Consider stopping and restarting with a clearer scope. "
            "ClaudeTokenAdvisor advises only — it cannot stop a live Claude Code run."
        ),
        estimated_benefit=(
            f"Staying within {thresholds['max_fix_cycles']} fix cycles per PR "
            "avoids runaway implement→review→fix loops."
        ),
    )


def rule_cache_economics(
    *,
    cache_hit_ratio: float,
    fresh_session_count: int,
    fresh_session_overhead_cost: float,
    session_id: Optional[str] = None,
) -> Optional[Recommendation]:
    """
    Emit an advisory recommendation when cache hit ratio is low.

    A ratio below 0.3 with fresh sessions incurring repeated cache-write cost
    signals that sessions are not reusing cached context effectively.
    Returns None when cache behavior is adequate (ratio ≥ 0.3).
    """
    if cache_hit_ratio >= 0.3:
        return None

    severity = "warning" if fresh_session_overhead_cost > 0.005 else "info"
    return Recommendation(
        session_id=session_id,
        severity=severity,
        type="low_cache_hit_ratio",
        message=(
            f"Cache hit ratio is {cache_hit_ratio:.1%} — "
            f"{fresh_session_count} fresh session(s) incurred "
            f"${fresh_session_overhead_cost:.4f} in repeated cache-write overhead."
        ),
        reason=(
            "Low cache hit ratio means context is not being served from cache, "
            "so each fresh session pays the full cache-write cost again. "
            "Longer sessions and extended-cache (1h) can reduce this overhead."
        ),
        evidence=json.dumps({
            "cache_hit_ratio": cache_hit_ratio,
            "fresh_session_count": fresh_session_count,
            "fresh_session_overhead_cost": fresh_session_overhead_cost,
        }),
        suggested_action=(
            "Keep sessions alive longer to benefit from cached context, "
            "or use 1-hour cache writes for large system prompts. "
            "Consider whether your orchestration pattern restarts sessions unnecessarily."
        ),
        estimated_benefit=(
            f"Reducing fresh-session overhead could save up to "
            f"${fresh_session_overhead_cost:.4f} per orchestration run."
        ),
    )


def rule_pr_efficiency(
    *,
    run_id: str,
    pr_number: int,
    efficiency_score: float,
    rationale: str,
    is_expensive: bool = False,
    is_inefficient: bool = False,
    session_id: Optional[str] = None,
) -> Optional[Recommendation]:
    """
    FR-008 — Emit an advisory recommendation for a poorly-scoring PR
    (efficiency_score < 4.0) or one flagged as top-3 expensive/inefficient.

    Returns None when the PR is performing adequately (score ≥ 4.0 and
    neither expensive nor inefficient flag is set).
    Notional values are estimates.
    """
    if efficiency_score >= 4.0 and not is_expensive and not is_inefficient:
        return None

    severity = "warning" if efficiency_score < 4.0 else "info"
    if is_expensive and is_inefficient:
        severity = "warning"

    flags: list[str] = []
    if is_expensive:
        flags.append("top-3 expensive")
    if is_inefficient:
        flags.append("bottom-3 efficient")
    flag_str = f" ({', '.join(flags)})" if flags else ""

    return Recommendation(
        session_id=session_id,
        severity=severity,
        type="pr_efficiency_low",
        message=(
            f"PR{pr_number} efficiency score {efficiency_score}/10{flag_str}. {rationale}"
        ),
        reason=rationale,
        evidence=json.dumps({
            "run_id": run_id,
            "pr_number": pr_number,
            "efficiency_score": efficiency_score,
            "is_expensive": is_expensive,
            "is_inefficient": is_inefficient,
        }),
        suggested_action=(
            "Review cost, loop count, and runtime for this PR. "
            "Consider tighter scope, fewer fix-cycles, and longer cache reuse. "
            "Notional values are estimates — advisory only."
        ),
        estimated_benefit=(
            "Reducing the lowest-efficiency PRs improves overall run cost-effectiveness."
        ),
    )


def rule_boilerplate_savings(
    *,
    top_sections: list[dict],
    total_saving_tokens: int,
    total_saving_usd: float,
    session_id: Optional[str] = None,
) -> Optional[Recommendation]:
    """
    FR-014 — Emit an advisory recommendation when repeated boilerplate sections
    are found across prompts and the estimated token saving is material (≥ 200 tokens).

    Returns None when no meaningful saving is available.
    All cost figures are notional estimates.
    """
    if total_saving_tokens < 200 or not top_sections:
        return None

    top = top_sections[0]
    move_to = top.get("move_to", "shared prompt prefix")
    occ = top.get("occurrences", 0)
    top_tokens = top.get("repeated_token_count", 0)

    return Recommendation(
        session_id=session_id,
        severity="info",
        type="boilerplate_savings",
        message=(
            f"Repeated boilerplate detected across prompts. "
            f"Top section appears {occ}× ({top_tokens:,} tokens repeated). "
            f"Est. saving: {total_saving_tokens:,} tokens / ${total_saving_usd:.4f} notional."
        ),
        reason=(
            f"Sections repeated across multiple prompts waste tokens on every call. "
            f"Moving shared content to {move_to} or a shared prefix eliminates the repetition."
        ),
        evidence=json.dumps({
            "total_saving_tokens": total_saving_tokens,
            "total_saving_usd": total_saving_usd,
            "section_count": len(top_sections),
            "top_hash": top.get("hash"),
            "top_occurrences": occ,
            "top_move_to": move_to,
        }),
        suggested_action=(
            f"Move the top repeated section to {move_to}. "
            "Common candidates: role/persona headers, shared instructions, "
            "project context blocks repeated in every orchestrator prompt."
        ),
        estimated_benefit=(
            f"Est. {total_saving_tokens:,} tokens / ${total_saving_usd:.4f} saved per run "
            "(notional — advisory only)."
        ),
    )


def compute_compact_clear_split_verdict(
    peak_context_tokens: int,
    repo_names: list[str],
    branches: list[str],
    session_id: Optional[str] = None,
) -> Optional[Recommendation]:
    """
    Return the highest-priority compact/clear/split verdict for a session.

    Priority (highest first):
      1. clear_too_large  — context ≥ 180k
      2. compact          — context 150k–179k
      3. clear_on_change  — context ≥ 100k AND repo/branch changed
      4. split            — session spans ≥ 3 task types

    Returns None when no rule fires (i.e. "Continue" is the implicit verdict).
    """
    rec = rule_clear_too_large(peak_context_tokens, session_id=session_id)
    if rec:
        return rec

    rec = rule_compact(peak_context_tokens, session_id=session_id)
    if rec:
        return rec

    rec = rule_clear_on_context_change(
        peak_context_tokens, repo_names, branches, session_id=session_id
    )
    if rec:
        return rec

    rec = rule_split_on_task_types(branches, session_id=session_id)
    if rec:
        return rec

    return None
