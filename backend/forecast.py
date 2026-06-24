"""
C1 — Weekly + Session Burn Forecast.

Pure computation functions; no DB access, no network calls.
The API layer queries the DB and calls these functions.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from typing import Optional


# Weekly cap thresholds (%) at which we report time-to-cross
_THRESHOLD_PCTS: list[int] = [50, 80, 90, 100]

# Projected-weekly-% at which advice escalates
_WARN_PCT = 80
_CRITICAL_PCT = 95


def next_weekly_reset_utc(now: datetime) -> datetime:
    """Return next Monday 00:00 UTC (calendar-week boundary)."""
    # weekday(): Monday=0 … Sunday=6
    days_ahead = (7 - now.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7  # already Monday → next Monday
    return (now + timedelta(days=days_ahead)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )


def _hours_to_threshold(
    current_tokens: int,
    cap_tokens: int,
    threshold_pct: int,
    rate_per_hour: float,
    hours_to_reset: float,
) -> Optional[float]:
    """
    Return hours until usage crosses `threshold_pct` of cap at the current rate.

    Returns:
        0.0         — threshold already exceeded now
        float > 0   — hours from now (capped at hours_to_reset)
        None        — rate is zero and threshold not yet crossed, or cap unknown
    """
    target = cap_tokens * threshold_pct / 100.0
    if current_tokens >= target:
        return 0.0
    if rate_per_hour <= 0:
        return None
    h = (target - current_tokens) / rate_per_hour
    return min(h, hours_to_reset)


def compute_model_forecast(
    model: str,
    weekly_tokens: int,
    cap_tokens: Optional[int],
    rate_per_hour: float,
    hours_to_reset: float,
    now: datetime,
) -> dict:
    """
    Compute forecast for one model.

    If cap_tokens is None (caps unknown), percentage fields are all None
    and only absolute/rate/projection values are returned.
    """
    projected_additional = max(0, rate_per_hour * hours_to_reset)
    projected_total = int(weekly_tokens + projected_additional)

    weekly_pct: Optional[float] = None
    projected_pct: Optional[float] = None
    time_to: dict[str, Optional[str]] = {}

    if cap_tokens:
        weekly_pct = round(weekly_tokens / cap_tokens * 100, 1)
        projected_pct = round(projected_total / cap_tokens * 100, 1)
        for pct in _THRESHOLD_PCTS:
            h = _hours_to_threshold(weekly_tokens, cap_tokens, pct, rate_per_hour, hours_to_reset)
            if h is None:
                time_to[f"time_to_{pct}pct"] = None
            elif h == 0.0:
                time_to[f"time_to_{pct}pct"] = "exceeded"
            else:
                time_to[f"time_to_{pct}pct"] = (now + timedelta(hours=h)).isoformat()
    else:
        for pct in _THRESHOLD_PCTS:
            time_to[f"time_to_{pct}pct"] = None

    return {
        "model": model,
        "weekly_tokens": weekly_tokens,
        "weekly_cap": cap_tokens,
        "weekly_pct": weekly_pct,
        "rate_per_hour": round(rate_per_hour, 1),
        "projected_total_tokens": projected_total,
        "projected_pct": projected_pct,
        **time_to,
    }


def _severity_and_advice(
    projected_pct: Optional[float],
    caps_known: bool,
    weekly_tokens_total: int,
    hours_to_reset: float,
) -> tuple[str, str]:
    """Return (severity, plain-English advice) for the overall forecast."""
    if not caps_known:
        h = int(hours_to_reset)
        return (
            "info",
            f"Cap unknown — you have used {weekly_tokens_total:,} tokens this week; "
            f"reset in ~{h}h. Enable tier detection for projected-% advice.",
        )
    if projected_pct is None:
        return "ok", "No usage this week."
    if projected_pct >= _CRITICAL_PCT:
        return (
            "critical",
            f"At current pace you will reach {projected_pct:.0f}% of your weekly cap before reset. "
            "Stop non-essential automation until reset.",
        )
    if projected_pct >= _WARN_PCT:
        return (
            "warning",
            f"At current pace you will reach {projected_pct:.0f}% of your weekly cap before reset. "
            "Reduce subagents, run /compact, and avoid long-context automation.",
        )
    return "ok", f"On pace — projected weekly usage is {projected_pct:.0f}%."


def compute_weekly_forecast(
    *,
    weekly_tokens_by_model: dict[str, int],
    rate_per_hour_by_model: dict[str, float],
    caps_by_model: dict[str, int],
    caps_known: bool,
    hours_to_reset: float,
    reset_at: str,
    now: Optional[datetime] = None,
) -> dict:
    """
    Pure forecast computation for weekly burn.

    Args:
        weekly_tokens_by_model: {model: tokens_consumed_last_7_days}
        rate_per_hour_by_model: {model: tokens_per_hour_recent}
        caps_by_model:          {model: weekly_cap_tokens} — empty when caps unknown
        caps_known:             False → degrade gracefully, no fake %
        hours_to_reset:         hours until next weekly reset
        reset_at:               ISO timestamp of next reset
        now:                    current UTC datetime (injectable for tests)

    Returns dict with:
        by_model, aggregate, severity, advice, caps_known,
        hours_to_reset, reset_at
    """
    _now = now or datetime.now(timezone.utc)

    by_model: list[dict] = []
    worst_projected_pct: Optional[float] = None

    for model, weekly_tokens in sorted(weekly_tokens_by_model.items()):
        cap = caps_by_model.get(model) if caps_known else None
        rate = rate_per_hour_by_model.get(model, 0.0)
        row = compute_model_forecast(model, weekly_tokens, cap, rate, hours_to_reset, _now)
        by_model.append(row)
        if row["projected_pct"] is not None:
            if worst_projected_pct is None or row["projected_pct"] > worst_projected_pct:
                worst_projected_pct = row["projected_pct"]

    # Aggregate totals (all models)
    total_weekly = sum(weekly_tokens_by_model.values())
    total_rate = sum(rate_per_hour_by_model.values())
    total_projected = int(total_weekly + max(0, total_rate * hours_to_reset))

    severity, advice = _severity_and_advice(
        worst_projected_pct, caps_known, total_weekly, hours_to_reset
    )

    return {
        "caps_known": caps_known,
        "hours_to_reset": round(hours_to_reset, 1),
        "reset_at": reset_at,
        "by_model": by_model,
        "aggregate": {
            "weekly_tokens": total_weekly,
            "rate_per_hour": round(total_rate, 1),
            "projected_total_tokens": total_projected,
        },
        "worst_projected_pct": worst_projected_pct,
        "severity": severity,
        "advice": advice,
    }
