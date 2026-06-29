"""
C9 (CTA-022) — Recommended-vs-actual model by task type.

Advisory only: never enforces model choice.
Conservative philosophy: recommend the cheapest model adequate for the task,
so users can identify where they are over-spending.

All notional cost values are estimates.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional

from .classify import classify_task_type

# Cheapest model adequate per task type (conservative advisory).
# None means no recommendation (task is unclassified).
TASK_MODEL_RECOMMENDATIONS: dict[str, Optional[str]] = {
    "implementation":   "claude-sonnet-4-6",   # reasoning needed
    "debugging":        "claude-sonnet-4-6",   # reasoning needed
    "code_review":      "claude-sonnet-4-6",   # reasoning needed
    "security_review":  "claude-sonnet-4-6",   # reasoning needed
    "planning":         "claude-sonnet-4-6",   # reasoning needed
    "testing":          "claude-haiku-4-5",    # mechanical / structured output
    "documentation":    "claude-haiku-4-5",    # mechanical / structured output
    "release":          "claude-haiku-4-5",    # changelog generation
    "automation":       "claude-haiku-4-5",    # script generation
    "unknown":          None,
}

# Relative cost tier (higher = more expensive).  Used to detect over-spending.
_MODEL_TIER: dict[str, int] = {
    "claude-haiku-4-5":            0,
    "claude-haiku-4-5-20251001":   0,  # dated alias
    "claude-sonnet-4-6":           1,
    "claude-opus-4-8":             2,
    "claude-fable-5":              3,
}

ADVISORY_NOTE = (
    "Advisory only — model choice is yours. "
    "Recommendations are conservative (cheapest model adequate for task). "
    "Notional cost values are estimates."
)

_MISMATCH_ADVICE: dict[str, str] = {
    "testing":       "claude-haiku-4-5 handles test writing efficiently at lower cost.",
    "documentation": "claude-haiku-4-5 handles structured documentation at lower cost.",
    "release":       "claude-haiku-4-5 handles changelog/release notes at lower cost.",
    "automation":    "claude-haiku-4-5 handles script generation at lower cost.",
    "implementation": "claude-sonnet-4-6 is adequate for implementation; Opus may be unnecessary.",
    "debugging":      "claude-sonnet-4-6 is adequate for most debugging; Opus may be unnecessary.",
    "code_review":    "claude-sonnet-4-6 is adequate for code reviews; Opus may be unnecessary.",
    "security_review": "claude-sonnet-4-6 is adequate for security reviews; Opus reserved for deep audits.",
    "planning":       "claude-sonnet-4-6 is adequate for planning; Opus may be unnecessary.",
}


def check_model_mismatch(actual_model: Optional[str], task_type: str) -> bool:
    """
    Return True when a costlier model than recommended was used.

    False when task_type is unknown, model is unknown to our tier table,
    or there is no mismatch.
    """
    recommended = TASK_MODEL_RECOMMENDATIONS.get(task_type)
    if not recommended or not actual_model:
        return False
    rec_tier = _MODEL_TIER.get(recommended, -1)
    act_tier = _MODEL_TIER.get(actual_model, -1)
    if rec_tier < 0 or act_tier < 0:
        return False
    return act_tier > rec_tier


def get_model_recommendations_by_task(
    conn: sqlite3.Connection,
    days: int = 7,
    run_id: Optional[str] = None,
) -> list[dict]:
    """
    Per-task-type table: recommended model vs actual models used.

    For each task type seen in the window returns:
      task_type, recommended_model, actual_models (list sorted cost DESC),
      has_mismatch, total_cost, total_tokens, session_count, advice.

    When run_id is supplied, restricts to sessions in that run (ignores days).
    Rows sorted by total_cost DESC.
    """
    overrides: dict[str, str] = {
        row["session_id"]: row["task_type"]
        for row in conn.execute(
            "SELECT session_id, task_type FROM task_type_overrides"
        ).fetchall()
    }

    if run_id is not None:
        pr_rows = conn.execute(
            "SELECT session_id FROM pr_runs WHERE run_id = ? AND session_id IS NOT NULL",
            (run_id,),
        ).fetchall()
        run_session_ids = [r["session_id"] for r in pr_rows]
        if not run_session_ids:
            return []
        ph = ",".join("?" * len(run_session_ids))
        session_filter = f"session_id IN ({ph})"
        filter_params: list = list(run_session_ids)
    else:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        session_filter = "timestamp >= ?"
        filter_params = [cutoff]

    # One row per (session_id, model): cost+tokens for that combination
    session_rows = conn.execute(
        f"""
        SELECT
            session_id,
            git_branch,
            model,
            COALESCE(SUM(notional_cost), 0) AS total_cost,
            COALESCE(SUM(
                input_tokens + output_tokens +
                cache_read_input_tokens +
                cache_write_5m_tokens + cache_write_1h_tokens
            ), 0) AS total_tokens
        FROM events
        WHERE event_type = 'assistant'
          AND {session_filter}
          AND model IS NOT NULL
        GROUP BY session_id, model
        """,
        filter_params,
    ).fetchall()

    # First prompt per session for keyword fallback
    prompt_rows = conn.execute(
        f"""
        SELECT session_id, user_text
        FROM prompts
        WHERE {session_filter}
          AND user_text IS NOT NULL AND user_text != ''
        ORDER BY session_id, timestamp ASC
        """,
        filter_params,
    ).fetchall()
    first_prompt: dict[str, str] = {}
    for row in prompt_rows:
        sid = row["session_id"]
        if sid not in first_prompt:
            first_prompt[sid] = row["user_text"]

    # Aggregation structure
    # task_type → {"total_cost", "total_tokens", "sessions", "models": {model → {"cost", "sessions"}}}
    by_task: dict[str, dict] = defaultdict(lambda: {
        "total_cost":   0.0,
        "total_tokens": 0,
        "sessions":     set(),      # distinct session_ids
        "models":       defaultdict(lambda: {"total_cost": 0.0, "sessions": set()}),
    })

    for row in session_rows:
        sid = row["session_id"]
        branch = row["git_branch"]
        model = row["model"]

        if sid in overrides:
            task_type = overrides[sid]
        else:
            task_type = classify_task_type(
                branch=branch,
                prompt_text=first_prompt.get(sid),
            )

        bucket = by_task[task_type]
        cost = float(row["total_cost"] or 0)
        tokens = int(row["total_tokens"] or 0)

        bucket["total_cost"] += cost
        bucket["total_tokens"] += tokens
        bucket["sessions"].add(sid)
        bucket["models"][model]["total_cost"] += cost
        bucket["models"][model]["sessions"].add(sid)

    result = []
    for task_type, data in by_task.items():
        recommended = TASK_MODEL_RECOMMENDATIONS.get(task_type)

        actual_models = sorted(
            [
                {
                    "model":         model,
                    "session_count": len(m_data["sessions"]),
                    "total_cost":    round(m_data["total_cost"], 6),
                }
                for model, m_data in data["models"].items()
            ],
            key=lambda x: x["total_cost"],
            reverse=True,
        )

        has_mismatch = any(
            check_model_mismatch(m["model"], task_type)
            for m in actual_models
        )

        result.append({
            "task_type":        task_type,
            "recommended_model": recommended,
            "actual_models":    actual_models,
            "has_mismatch":     has_mismatch,
            "total_cost":       round(data["total_cost"], 6),
            "total_tokens":     data["total_tokens"],
            "session_count":    len(data["sessions"]),
            "advice":           _MISMATCH_ADVICE.get(task_type) if has_mismatch else None,
        })

    result.sort(key=lambda x: x["total_cost"], reverse=True)
    return result


def _savings_estimate(
    conn: sqlite3.Connection,
    session_id: str,
    actual_model: str,
    recommended_model: str,
) -> float:
    """
    Estimate notional savings (USD) if the session had used recommended_model.
    Computed from the session's actual token breakdown via pricing.json rates.
    Returns 0.0 when no token data or models unknown to pricing table.
    Advisory only — estimate only.
    """
    from .config import load_pricing  # noqa: PLC0415

    rates = load_pricing()
    ar = rates.get(actual_model, {})
    rr = rates.get(recommended_model, {})
    if not ar or not rr:
        return 0.0

    tok_row = conn.execute(
        """
        SELECT
            COALESCE(SUM(total_input_tokens), 0)          AS inp,
            COALESCE(SUM(total_output_tokens), 0)         AS out,
            COALESCE(SUM(total_cache_read_tokens), 0)     AS cr,
            COALESCE(SUM(total_cache_write_5m_tokens), 0) AS cw5,
            COALESCE(SUM(total_cache_write_1h_tokens), 0) AS cw1
        FROM prompts WHERE session_id = ?
        """,
        (session_id,),
    ).fetchone()
    if not tok_row:
        return 0.0

    def _cost(r: dict) -> float:
        return (
            tok_row["inp"]  * r.get("input", 0)
            + tok_row["out"]  * r.get("output", 0)
            + tok_row["cr"]   * r.get("cache_read", 0)
            + tok_row["cw5"]  * r.get("cache_write_5m", 0)
            + tok_row["cw1"]  * r.get("cache_write_1h", 0)
        ) / 1_000_000

    return max(0.0, _cost(ar) - _cost(rr))


def get_run_model_recommendations(
    conn: sqlite3.Connection,
    run_id: str,
) -> dict:
    """
    Per-PR model recommendation rollup for an orchestration run.

    For each pr_run:
      - Classifies task type from the PR's branch (via classify_task_type).
      - Looks up the recommended model (cheapest adequate for task type).
      - Determines actual model from the session's events (most-used by event count).
      - Sets has_mismatch when a costlier model was used than recommended.
      - Estimates potential_savings_usd using pricing.json rates on actual token counts.

    Run-level potential_savings_usd is the sum across mismatched PRs.
    All cost values are notional estimates — advisory only.
    """
    pr_rows = conn.execute(
        """
        SELECT pr_number, session_id, branch
        FROM pr_runs WHERE run_id = ? ORDER BY pr_number ASC
        """,
        (run_id,),
    ).fetchall()

    if not pr_rows:
        return {
            "per_pr": [],
            "potential_savings_usd": 0.0,
            "advisory_note": ADVISORY_NOTE,
        }

    per_pr: list[dict] = []
    total_savings = 0.0

    for pr in pr_rows:
        pr_num = pr["pr_number"]
        session_id = pr["session_id"]
        branch = pr["branch"]

        task_type = classify_task_type(branch=branch)
        recommended_model = TASK_MODEL_RECOMMENDATIONS.get(task_type)

        actual_model: Optional[str] = None
        if session_id:
            m_row = conn.execute(
                """
                SELECT model, COUNT(*) AS cnt
                FROM events
                WHERE session_id = ? AND event_type = 'assistant' AND model IS NOT NULL
                GROUP BY model ORDER BY cnt DESC LIMIT 1
                """,
                (session_id,),
            ).fetchone()
            actual_model = m_row["model"] if m_row else None

        has_mismatch = check_model_mismatch(actual_model, task_type)

        savings = 0.0
        if has_mismatch and actual_model and recommended_model and session_id:
            savings = _savings_estimate(conn, session_id, actual_model, recommended_model)

        total_savings += savings

        per_pr.append({
            "pr_number":             pr_num,
            "task_type":             task_type,
            "recommended_model":     recommended_model,
            "actual_model":          actual_model,
            "has_mismatch":          has_mismatch,
            "potential_savings_usd": round(savings, 6),
        })

    return {
        "per_pr":                per_pr,
        "potential_savings_usd": round(total_savings, 6),
        "advisory_note":         ADVISORY_NOTE,
    }


def get_model_recommendations_aggregate(
    conn: sqlite3.Connection,
    days: int = 7,
) -> dict:
    """Aggregate mismatch summary across all task types in the window."""
    rows = get_model_recommendations_by_task(conn, days=days)
    n = len(rows)
    n_mismatch = sum(1 for r in rows if r["has_mismatch"])
    return {
        "task_types_seen":          n,
        "task_types_with_mismatch": n_mismatch,
        "mismatch_rate":            round(n_mismatch / n, 3) if n else 0.0,
    }
