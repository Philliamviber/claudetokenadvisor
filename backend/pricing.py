"""
Notional cost computation using pricing.json.
User is on Pro/Max subscription — these $ figures are reference-only.
Unknown model IDs return None cost and emit a warning.
"""
import logging
from typing import Optional
from .config import load_pricing

logger = logging.getLogger(__name__)

_UNKNOWN_MODELS: set[str] = set()


def _rates() -> dict:
    return load_pricing()


def compute_turn_cost(
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read_input_tokens: int = 0,
    ephemeral_5m_input_tokens: int = 0,
    ephemeral_1h_input_tokens: int = 0,
) -> Optional[float]:
    """
    Compute notional cost (USD) for one assistant turn.

    Returns None if the model is not in pricing.json (and logs a warning once).
    """
    rates = _rates()
    if model not in rates:
        if model not in _UNKNOWN_MODELS:
            logger.warning("Unknown model ID '%s' — cost cannot be computed.", model)
            _UNKNOWN_MODELS.add(model)
        return None

    r = rates[model]
    cost = (
        input_tokens * r["input"]
        + output_tokens * r["output"]
        + cache_read_input_tokens * r["cache_read"]
        + ephemeral_5m_input_tokens * r["cache_write_5m"]
        + ephemeral_1h_input_tokens * r["cache_write_1h"]
    ) / 1_000_000

    return cost


def compute_turn_cost_from_usage(model: str, usage: dict) -> Optional[float]:
    """Convenience wrapper that unpacks a usage dict from the JSONL event."""
    cache_creation = usage.get("cache_creation") or {}
    return compute_turn_cost(
        model=model,
        input_tokens=usage.get("input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
        cache_read_input_tokens=usage.get("cache_read_input_tokens", 0),
        ephemeral_5m_input_tokens=cache_creation.get("ephemeral_5m_input_tokens", 0),
        ephemeral_1h_input_tokens=cache_creation.get("ephemeral_1h_input_tokens", 0),
    )


def known_models() -> list[str]:
    return list(_rates().keys())


def unknown_model_ids() -> list[str]:
    return list(_UNKNOWN_MODELS)
