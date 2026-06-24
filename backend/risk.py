"""
C2 — Session Risk Score (available factors for PR11).

Weighted score 0–100 from five factors:
  context_tokens       weight 30  — available
  subagent_fanout      weight 25  — available
  weekly_usage_pct     weight 10  — available
  repeated_errors      weight 20  — DEFERRED to PR17
  cost_since_no_change weight 15  — DEFERRED to PR17

partial_signals=True until all five factors are active (PR17).
Maximum achievable score in PR11 = 65 (High band).
Distinct from AI prompt_score (stored in the reviews table).
"""
from __future__ import annotations

from typing import Optional

# ---------------------------------------------------------------------------
# Factor weights (all five sum to 100)
# ---------------------------------------------------------------------------
WEIGHT_CONTEXT = 30
WEIGHT_FANOUT = 25
WEIGHT_ERRORS = 20           # deferred — PR17
WEIGHT_COST_NO_CHANGE = 15   # deferred — PR17
WEIGHT_WEEKLY_PCT = 10

# ---------------------------------------------------------------------------
# Score → level thresholds
# (same bands as the final five-factor score; pinned by tests)
# ---------------------------------------------------------------------------
LEVEL_THRESHOLDS: list[tuple[int, str]] = [
    (75, "critical"),
    (50, "high"),
    (25, "medium"),
    (0,  "low"),
]


def _context_component(context_tokens: int) -> int:
    """Map peak context_tokens_estimate to a 0–30 contribution."""
    if context_tokens >= 180_000:
        return 30
    if context_tokens >= 150_000:
        return 22
    if context_tokens >= 100_000:
        return 15
    if context_tokens >= 50_000:
        return 6
    return 0


def _fanout_component(fanout: int) -> int:
    """Map max subagent fan-out count to a 0–25 contribution."""
    if fanout >= 6:
        return 25
    if fanout >= 3:
        return 16
    if fanout >= 1:
        return 8
    return 0


def _weekly_pct_component(weekly_pct: Optional[float]) -> int:
    """
    Map worst weekly usage % to a 0–10 contribution.
    Returns 0 when weekly_pct is None (caps unknown — no fake score).
    """
    if weekly_pct is None:
        return 0
    if weekly_pct >= 95:
        return 10
    if weekly_pct >= 80:
        return 7
    if weekly_pct >= 50:
        return 4
    return 0


def score_label(score: int) -> str:
    """Map a 0–100 score to a risk level label."""
    for threshold, label in LEVEL_THRESHOLDS:
        if score >= threshold:
            return label
    return "low"


def _recommendation_text(level: str) -> str:
    if level == "critical":
        return (
            "Pause — save a handoff note, run /clear or split this task, "
            "and review automation before continuing."
        )
    if level == "high":
        return (
            "Act soon — run /compact to reduce context and consider "
            "reducing subagent fan-out."
        )
    if level == "medium":
        return (
            "Monitor — risk factors are elevated. "
            "Consider /compact if context continues to grow."
        )
    return "Continue — session risk is low."


def compute_session_risk(
    *,
    session_id: Optional[str] = None,
    peak_context_tokens: Optional[int] = None,
    max_subagent_fanout: Optional[int] = None,
    weekly_pct: Optional[float] = None,
) -> dict:
    """
    Compute session risk score from available factors.

    Factors available in PR11: context (30), fan-out (25), weekly usage % (10).
    Deferred to PR17: repeated_errors (20), cost_since_last_change (15).
    Maximum score with partial signals = 65 (High band; Critical requires PR17).

    Returns:
        {
            "session_id": str | None,
            "score": int,              # 0–65 partial; 0–100 after PR17
            "level": str,              # "low" | "medium" | "high" | "critical"
            "partial_signals": bool,   # True until PR17 adds error/cost factors
            "factors": list[dict],     # sorted by contribution desc
            "recommendation": str,
        }
    """
    ctx_tokens = peak_context_tokens or 0
    fanout = max_subagent_fanout or 0

    ctx_contrib = _context_component(ctx_tokens)
    fanout_contrib = _fanout_component(fanout)
    weekly_contrib = _weekly_pct_component(weekly_pct)

    score = ctx_contrib + fanout_contrib + weekly_contrib

    factors = [
        {
            "name": "context_tokens",
            "weight": WEIGHT_CONTEXT,
            "contribution": ctx_contrib,
            "available": True,
        },
        {
            "name": "subagent_fanout",
            "weight": WEIGHT_FANOUT,
            "contribution": fanout_contrib,
            "available": True,
        },
        {
            "name": "weekly_usage_pct",
            "weight": WEIGHT_WEEKLY_PCT,
            "contribution": weekly_contrib,
            "available": True,
        },
        {
            "name": "repeated_errors",
            "weight": WEIGHT_ERRORS,
            "contribution": 0,
            "available": False,
        },
        {
            "name": "cost_since_last_change",
            "weight": WEIGHT_COST_NO_CHANGE,
            "contribution": 0,
            "available": False,
        },
    ]
    # Sort by contribution desc, then weight desc as tiebreaker
    factors.sort(key=lambda f: (-f["contribution"], -f["weight"]))

    level = score_label(score)

    return {
        "session_id": session_id,
        "score": score,
        "level": level,
        "partial_signals": True,
        "factors": factors,
        "recommendation": _recommendation_text(level),
    }
