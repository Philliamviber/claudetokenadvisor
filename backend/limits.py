"""
Layer-1 auto-detect plan tier from ~/.claude.json.
Shipped caps table for known tiers.
Layer-3 graceful degradation when tier/caps are unknown.
"""
import json
import logging
from pathlib import Path
from typing import Optional
from .config import settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Shipped caps table (best-known defaults for Pro/Max tiers).
# These are approximate — user can override via Settings.
# Tokens are approximate 5-hour window caps per model bucket and weekly caps.
# ---------------------------------------------------------------------------
TIER_CAPS: dict[str, dict] = {
    "default_claude_ai": {
        # ~5-hour window (rolling) — aggregate across all models
        "window_5h_tokens": 2_000_000,
        # Weekly per-model caps (approximate for Pro plan)
        "weekly_per_model": {
            "claude-opus-4-8": 500_000,
            "claude-sonnet-4-6": 5_000_000,
            "claude-haiku-4-5": 20_000_000,
        },
        "label": "Claude Pro (default_claude_ai)",
    },
    "claude_max_5x": {
        "window_5h_tokens": 10_000_000,
        "weekly_per_model": {
            "claude-opus-4-8": 2_500_000,
            "claude-sonnet-4-6": 25_000_000,
            "claude-haiku-4-5": 100_000_000,
        },
        "label": "Claude Max 5x",
    },
    "claude_max_20x": {
        "window_5h_tokens": 40_000_000,
        "weekly_per_model": {
            "claude-opus-4-8": 10_000_000,
            "claude-sonnet-4-6": 100_000_000,
            "claude-haiku-4-5": 400_000_000,
        },
        "label": "Claude Max 20x",
    },
}

# Tier to use when we cannot determine the actual tier
_FALLBACK_TIER = "default_claude_ai"


def detect_tier() -> Optional[str]:
    """
    Read ~/.claude.json and extract oauthAccount.organizationRateLimitTier.
    Returns None (not raises) if the file is missing or the field is absent.
    """
    try:
        claude_json_path = settings.claude_json_path
        if not claude_json_path.exists():
            logger.debug("~/.claude.json not found at %s", claude_json_path)
            return None
        with open(claude_json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        tier = (
            data.get("oauthAccount", {}).get("organizationRateLimitTier")
            or data.get("organizationRateLimitTier")
        )
        if tier:
            logger.info("Detected plan tier from ~/.claude.json: %s", tier)
        return tier
    except Exception as e:  # noqa: BLE001
        logger.warning("Could not read tier from ~/.claude.json: %s", e)
        return None


def resolve_tier() -> str:
    """
    Return the effective tier string, precedence:
    1. settings.plan_tier if explicitly set (not 'auto')
    2. auto-detected from ~/.claude.json
    3. fallback default
    """
    if settings.plan_tier and settings.plan_tier != "auto":
        return settings.plan_tier
    detected = detect_tier()
    if detected:
        return detected
    return _FALLBACK_TIER


def get_caps(tier: Optional[str] = None) -> dict:
    """
    Return the caps dict for the given tier (or resolve automatically).

    Always returns a dict with keys:
      - known: bool — False when tier is unrecognized (Layer-3 degradation)
      - tier: str
      - label: str
      - window_5h_tokens: int | None
      - weekly_per_model: dict[str, int]
      - cap_5h_tokens_override: int | None  (from settings)
    """
    effective_tier = tier or resolve_tier()

    # Apply user overrides from settings first
    caps_override_5h = settings.cap_5h_tokens

    if effective_tier in TIER_CAPS:
        base = TIER_CAPS[effective_tier]
        return {
            "known": True,
            "tier": effective_tier,
            "label": base["label"],
            "window_5h_tokens": caps_override_5h if caps_override_5h else base["window_5h_tokens"],
            "weekly_per_model": base["weekly_per_model"],
        }
    else:
        logger.warning(
            "Unrecognized tier '%s' — caps unknown, showing absolute totals only",
            effective_tier,
        )
        return {
            "known": False,
            "tier": effective_tier,
            "label": f"Unknown tier ({effective_tier})",
            "window_5h_tokens": caps_override_5h,  # None unless user overrides
            "weekly_per_model": {},
        }


def all_known_tiers() -> list[str]:
    return list(TIER_CAPS.keys())
