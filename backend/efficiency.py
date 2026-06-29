"""
FR-008: Per-PR efficiency scoring for orchestration runs.

Formula
-------
A 1–10 efficiency score is computed for each pr_runs row relative to its
peers in the same run.  Higher is better.

Factors and weights (sum to 1.0):
  notional_cost      0.25  lower is better  (cost pressure)
  total_tokens       0.20  lower is better  (token pressure)
  runtime_minutes    0.15  lower is better  (time pressure)
  loop_count         0.15  lower is better  (rework pressure; 0 is ideal)
  cache_hit_ratio    0.10  higher is better (cache efficiency; from prompts table)
  review_score       0.10  higher is better (0–100 from reviews; skipped if NULL)
  outcome            0.05  GREEN=1.0, success=0.8, done=0.7, unknown=0.5, RED=0.0

Normalization
-------------
For each available (non-NULL) factor, apply min-max across all peers within
the same run:
  lower-is-better  →  norm = (max - v) / (max - min)
  higher-is-better →  norm = (v - min) / (max - min)
When max == min (all peers identical) the normalized score is 1.0 (no penalty).
Missing factors are omitted and weights are redistributed proportionally.

Final score: weighted_mean * 9 + 1, clamped to [1, 10], rounded to 2 d.p.
Single-PR runs default to 5.0 (no peers for normalization).
"""
from __future__ import annotations

import sqlite3
from typing import Optional

# ---------------------------------------------------------------------------
# Factor registry
# ---------------------------------------------------------------------------

# (name, weight, higher_is_better)
_FACTORS: list[tuple[str, float, bool]] = [
    ("notional_cost",    0.25, False),
    ("total_tokens",     0.20, False),
    ("runtime_minutes",  0.15, False),
    ("loop_count",       0.15, False),
    ("cache_hit_ratio",  0.10, True),
    ("review_score",     0.10, True),
    ("outcome",          0.05, True),
]

_FACTOR_NAMES = [f[0] for f in _FACTORS]

_OUTCOME_SCORES: dict[str, float] = {
    "GREEN":   1.0,
    "success": 0.8,
    "done":    0.7,
    "pending": 0.5,
    "unknown": 0.5,
    "YELLOW":  0.4,
    "redflag": 0.0,
    "RED":     0.0,
    "failed":  0.0,
    "blocked": 0.0,
}

_DRAG_LABELS: dict[str, str] = {
    "notional_cost":   "high cost",
    "total_tokens":    "high token use",
    "runtime_minutes": "long runtime",
    "loop_count":      "many fix loops",
    "cache_hit_ratio": "low cache reuse",
    "review_score":    "low review score",
    "outcome":         "poor outcome flag",
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _outcome_value(pr: dict) -> float:
    """Map flag_status / status to a 0–1 outcome score."""
    flag = (pr.get("flag_status") or "").upper()
    if flag == "GREEN":
        return 1.0
    if flag == "RED":
        return 0.0
    status = (pr.get("status") or "").lower()
    return _OUTCOME_SCORES.get(status, 0.5)


def _cache_hit_ratio(conn: sqlite3.Connection, session_id: Optional[str]) -> Optional[float]:
    """Compute cache_hit_ratio from the prompts table for a given session."""
    if not session_id:
        return None
    row = conn.execute(
        """
        SELECT
            COALESCE(SUM(total_cache_read_tokens), 0) AS cache_read,
            COALESCE(SUM(total_input_tokens), 0)      AS input_tok
        FROM prompts
        WHERE session_id = ?
        """,
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    cache_read = row["cache_read"] or 0
    input_tok  = row["input_tok"]  or 0
    denom = cache_read + input_tok
    return (cache_read / denom) if denom > 0 else None


def _minmax_norm(value: float, mn: float, mx: float, higher_is_better: bool) -> float:
    """Min-max normalize value to [0, 1]; return 1.0 when range is zero (no signal)."""
    span = mx - mn
    if span <= 0:
        return 1.0
    if higher_is_better:
        return (value - mn) / span
    return (mx - value) / span


def _score_one(
    raw: dict[str, Optional[float]],
    all_raw: list[dict[str, Optional[float]]],
) -> float:
    """
    Score one PR (raw) relative to all peers (all_raw).
    Returns efficiency score in [1, 10].
    """
    if len(all_raw) <= 1:
        return 5.0  # single PR in run — no peers for comparison

    weighted_sum = 0.0
    total_weight = 0.0

    for name, weight, higher_is_better in _FACTORS:
        v = raw.get(name)
        if v is None:
            continue

        peer_vals = [p[name] for p in all_raw if p.get(name) is not None]
        if not peer_vals:
            continue

        mn = min(peer_vals)
        mx = max(peer_vals)
        norm = _minmax_norm(v, mn, mx, higher_is_better)
        weighted_sum += weight * norm
        total_weight += weight

    if total_weight <= 0:
        return 5.0

    raw_score = 1.0 + (weighted_sum / total_weight) * 9.0
    return max(1.0, min(10.0, round(raw_score, 2)))


def _explain(
    pr: dict,
    raw: dict[str, Optional[float]],
    all_raw: list[dict[str, Optional[float]]],
    score: float,
    is_expensive: bool,
    is_inefficient: bool,
) -> str:
    """Return a concise advisor rationale for a PR's efficiency score."""
    parts: list[str] = []

    pr_label = f"PR{pr['pr_number']}"
    if score >= 7.5:
        parts.append(f"{pr_label} scored well ({score}/10).")
    elif score >= 5.0:
        parts.append(f"{pr_label} scored average ({score}/10).")
    else:
        parts.append(f"{pr_label} scored below average ({score}/10).")

    # Identify factors dragging the score below the median of peers
    drags: list[str] = []
    for name, _weight, higher_is_better in _FACTORS:
        v = raw.get(name)
        if v is None:
            continue
        peer_vals = sorted(
            p[name] for p in all_raw if p.get(name) is not None
        )
        if len(peer_vals) < 2:
            continue
        median = peer_vals[len(peer_vals) // 2]
        if higher_is_better and v < median:
            drags.append(name)
        elif not higher_is_better and v > median:
            drags.append(name)

    if drags:
        drag_strs = [_DRAG_LABELS.get(d, d) for d in drags]
        parts.append(f"Dragged by: {', '.join(drag_strs)}.")

    if is_expensive:
        parts.append("Top-3 most expensive PR in this run.")
    if is_inefficient:
        parts.append("Bottom-3 least efficient PR in this run.")

    outcome = raw.get("outcome", 0.5)
    if outcome is not None and outcome <= 0.0:
        flag = pr.get("flag_status") or pr.get("status") or "RED"
        parts.append(f"Flagged {flag} — outcome penalty applied.")

    return " ".join(parts)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_run_efficiency(
    conn: sqlite3.Connection,
    run_id: str,
) -> list[dict]:
    """
    Compute efficiency scores for all pr_runs in a run, ranked best-first.

    Each returned dict contains:
      pr_number, session_id, efficiency_score (1-10),
      is_expensive (top-3 by cost), is_inefficient (bottom-3 by score),
      notional_cost, total_tokens, runtime_minutes, loop_count,
      cache_hit_ratio, review_score, flag_status, status, outcome, rationale.
    """
    rows = conn.execute(
        """
        SELECT pr_number, session_id, flag_status, status,
               notional_cost, total_tokens, runtime_minutes, loop_count, review_score
        FROM pr_runs
        WHERE run_id = ?
        ORDER BY pr_number ASC
        """,
        (run_id,),
    ).fetchall()

    if not rows:
        return []

    prs = [dict(r) for r in rows]

    # Enrich with computed fields
    for pr in prs:
        pr["cache_hit_ratio"] = _cache_hit_ratio(conn, pr.get("session_id"))
        pr["outcome"] = _outcome_value(pr)

    # Build raw_values list for normalization
    all_raw: list[dict[str, Optional[float]]] = [
        {name: pr.get(name) for name in _FACTOR_NAMES}
        for pr in prs
    ]

    # Score each PR
    scores = [_score_one(all_raw[i], all_raw) for i in range(len(prs))]

    # Outlier flags: top-3 most expensive by notional_cost
    costs_indexed = sorted(
        enumerate(pr.get("notional_cost") or 0.0 for pr in prs),
        key=lambda x: -x[1],
    )
    expensive_idxs = {idx for idx, _ in costs_indexed[:3]}

    # Bottom-3 least efficient by score (only when >3 PRs so flags are meaningful)
    score_indexed = sorted(enumerate(scores), key=lambda x: x[1])
    inefficient_idxs: set[int] = (
        {idx for idx, _ in score_indexed[:3]} if len(prs) > 3 else set()
    )

    results = []
    for i, pr in enumerate(prs):
        score = scores[i]
        is_exp   = i in expensive_idxs
        is_ineff = i in inefficient_idxs
        rationale = _explain(pr, all_raw[i], all_raw, score, is_exp, is_ineff)
        results.append({
            "pr_number":        pr["pr_number"],
            "session_id":       pr.get("session_id"),
            "efficiency_score": score,
            "is_expensive":     is_exp,
            "is_inefficient":   is_ineff,
            "notional_cost":    pr.get("notional_cost"),
            "total_tokens":     pr.get("total_tokens"),
            "runtime_minutes":  pr.get("runtime_minutes"),
            "loop_count":       pr.get("loop_count"),
            "cache_hit_ratio":  pr.get("cache_hit_ratio"),
            "review_score":     pr.get("review_score"),
            "flag_status":      pr.get("flag_status"),
            "status":           pr.get("status"),
            "outcome":          pr["outcome"],
            "rationale":        rationale,
        })

    # Return ranked best-first
    return sorted(results, key=lambda r: r["efficiency_score"], reverse=True)


def populate_efficiency_for_run(conn: sqlite3.Connection, run_id: str) -> int:
    """
    Compute and persist efficiency_score into pr_runs for every PR in a run.
    Returns the number of rows updated.
    """
    scored = compute_run_efficiency(conn, run_id)
    updated = 0
    for pr in scored:
        conn.execute(
            """
            UPDATE pr_runs
            SET efficiency_score = ?
            WHERE run_id = ? AND pr_number = ?
            """,
            (pr["efficiency_score"], run_id, pr["pr_number"]),
        )
        updated += 1
    return updated
