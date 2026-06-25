"""
Notional pricing for sources that report tokens but not dollars (B and C).

Source A (the Admin Cost API) returns real USD, so these rates are NOT used for
it — they only estimate cost for local-transcript and OTEL token counts.

Rates are USD per 1,000,000 tokens. Cache-read is ~0.1x input; cache-write is
1.25x input for the 5-minute TTL and 2x for the 1-hour TTL.
Keep this table in sync with platform.claude.com/docs/en/about-claude/pricing.
"""
from __future__ import annotations

# model_id: (input, output) per 1M tokens
_BASE_RATES: dict[str, tuple[float, float]] = {
    "claude-fable-5": (10.0, 50.0),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-opus-4-7": (5.0, 25.0),
    "claude-opus-4-6": (5.0, 25.0),
    "claude-opus-4-5": (5.0, 25.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-sonnet-4-5": (3.0, 15.0),
    "claude-haiku-4-5": (1.0, 5.0),
}


def _normalize(model: str | None) -> str | None:
    if not model:
        return None
    m = model.strip()
    # strip date suffixes / -fast / [1m] etc. to a known base id
    for known in _BASE_RATES:
        if m == known or m.startswith(known):
            return known
    return None


def model_known(model: str | None) -> bool:
    return _normalize(model) is not None


def rates_for(model: str | None) -> dict[str, float] | None:
    """Per-1M-token rates for all token classes, or None if model unknown."""
    base = _normalize(model)
    if base is None:
        return None
    inp, out = _BASE_RATES[base]
    return {
        "input": inp,
        "output": out,
        "cache_read": inp * 0.1,
        "cache_write_5m": inp * 1.25,
        "cache_write_1h": inp * 2.0,
    }


def estimate_cost(
    model: str | None,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_write_5m_tokens: int = 0,
    cache_write_1h_tokens: int = 0,
) -> float | None:
    """Notional USD cost for a bundle of tokens, or None for unknown models."""
    r = rates_for(model)
    if r is None:
        return None
    return (
        input_tokens * r["input"]
        + output_tokens * r["output"]
        + cache_read_tokens * r["cache_read"]
        + cache_write_5m_tokens * r["cache_write_5m"]
        + cache_write_1h_tokens * r["cache_write_1h"]
    ) / 1_000_000


def known_models() -> list[str]:
    return list(_BASE_RATES.keys())
