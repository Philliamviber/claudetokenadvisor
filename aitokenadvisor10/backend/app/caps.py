"""
Rate-limit / cap tracking.

IMPORTANT: Anthropic does not publish exact numeric token caps for Pro/Max
subscriptions. Unlike the previous prototype, we do NOT ship invented caps as if
they were authoritative. Caps are 0 (hidden) by default; the user sets them in
the UI or via env (CAP_5H_WINDOW_TOKENS / CAP_WEEKLY_TOKENS) to match their plan.

For Console/API organizations the real lever is the Rate Limits API and actual
spend (source A), so this view is most meaningful for subscription users who
have observed their own limits.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import db
from .config import settings


def _cap(key_env: int, setting_key: str) -> int:
    """Setting (UI override) wins over env default; 0 means hidden."""
    v = db.get_setting(setting_key)
    if v is not None:
        try:
            return int(v)
        except ValueError:
            return key_env
    return key_env


def window_cap() -> int:
    return _cap(settings.cap_5h_window_tokens, "cap_5h_window_tokens")


def weekly_cap() -> int:
    return _cap(settings.cap_weekly_tokens, "cap_weekly_tokens")


def _sum_tokens_since(since_iso: str) -> int:
    """Total tokens (all classes) across usage_buckets since the given time."""
    with db.conn_ctx() as conn:
        row = conn.execute(
            """
            SELECT COALESCE(SUM(uncached_input_tokens + cache_read_tokens
                   + cache_creation_tokens + output_tokens), 0) AS total
            FROM usage_buckets WHERE bucket_start >= ?
            """,
            (since_iso,),
        ).fetchone()
        return int(row["total"] or 0)


def status() -> dict:
    now = datetime.now(timezone.utc)
    w_start = (now - timedelta(hours=5)).isoformat()
    wk_start = (now - timedelta(days=7)).isoformat()

    w_cap = window_cap()
    wk_cap = weekly_cap()
    w_used = _sum_tokens_since(w_start)
    wk_used = _sum_tokens_since(wk_start)

    def pct(used: int, cap: int) -> float | None:
        return round(used / cap * 100, 1) if cap > 0 else None

    return {
        "approximate": True,
        "note": (
            "Caps are user-configured; Anthropic does not publish exact limits. "
            "Set them in Settings to match your plan."
        ),
        "window_5h": {
            "used_tokens": w_used,
            "cap_tokens": w_cap or None,
            "pct": pct(w_used, w_cap),
            "resets_at": (now + timedelta(hours=5)).isoformat(),
        },
        "weekly": {
            "used_tokens": wk_used,
            "cap_tokens": wk_cap or None,
            "pct": pct(wk_used, wk_cap),
        },
    }
