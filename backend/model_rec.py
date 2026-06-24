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
) -> list[dict]:
    """
    Per-task-type table: recommended model vs actual models used.

    For each task type seen in the window returns:
      task_type, recommended_model, actual_models (list sorted cost DESC),
      has_mismatch, total_cost, total_tokens, session_count, advice.

    Rows sorted by total_cost DESC.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    overrides: dict[str, str] = {
        row["session_id"]: row["task_type"]
        for row in conn.execute(
            "SELECT session_id, task_type FROM task_type_overrides"
        ).fetchall()
    }

    # One row per (session_id, model): cost+tokens for that combination
    session_rows = conn.execute(
        """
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
          AND timestamp >= ?
          AND model IS NOT NULL
        GROUP BY session_id, model
        """,
        (cutoff,),
    ).fetchall()

    # First prompt per session for keyword fallback
    prompt_rows = conn.execute(
        """
        SELECT session_id, user_text
        FROM prompts
        WHERE timestamp >= ?
          AND user_text IS NOT NULL AND user_text != ''
        ORDER BY session_id, timestamp ASC
        """,
        (cutoff,),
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
