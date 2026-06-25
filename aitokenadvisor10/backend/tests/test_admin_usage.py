"""Unit tests for the Admin Usage & Cost API parsers (no network)."""
from app.sources import admin_usage


def test_parse_usage_flat_fields():
    payload = {
        "data": [
            {
                "starting_at": "2026-06-01T00:00:00Z",
                "ending_at": "2026-06-02T00:00:00Z",
                "results": [
                    {
                        "model": "claude-opus-4-8",
                        "workspace_id": "wrkspc_1",
                        "service_tier": "standard",
                        "uncached_input_tokens": 1000,
                        "cache_read_input_tokens": 500,
                        "cache_creation_input_tokens": 200,
                        "output_tokens": 300,
                    }
                ],
            }
        ],
        "has_more": False,
    }
    rows = admin_usage.parse_usage_response(payload)
    assert len(rows) == 1
    r = rows[0]
    assert r["model"] == "claude-opus-4-8"
    assert r["uncached_input_tokens"] == 1000
    assert r["cache_read_tokens"] == 500
    assert r["cache_creation_tokens"] == 200
    assert r["output_tokens"] == 300
    assert r["bucket_start"] == "2026-06-01T00:00:00Z"


def test_parse_usage_nested_cache_creation():
    payload = {
        "data": [
            {
                "starting_at": "2026-06-01T00:00:00Z",
                "results": [
                    {
                        "model": "claude-sonnet-4-6",
                        "input_tokens": 10,
                        "cache_creation": {
                            "ephemeral_5m_input_tokens": 4,
                            "ephemeral_1h_input_tokens": 6,
                        },
                        "output_tokens": 5,
                    }
                ],
            }
        ]
    }
    rows = admin_usage.parse_usage_response(payload)
    assert rows[0]["cache_creation_tokens"] == 10
    assert rows[0]["uncached_input_tokens"] == 10  # falls back to input_tokens


def test_parse_usage_empty():
    assert admin_usage.parse_usage_response({}) == []
    assert admin_usage.parse_usage_response({"data": []}) == []


def test_parse_cost_amounts():
    payload = {
        "data": [
            {
                "starting_at": "2026-06-01T00:00:00Z",
                "results": [
                    {
                        "workspace_id": "wrkspc_1",
                        "description": "Claude Opus 4.8 Output Tokens",
                        "model": "claude-opus-4-8",
                        "amount": "1234.5",
                        "currency": "USD",
                        "cost_type": "tokens",
                    }
                ],
            }
        ],
        "has_more": False,
    }
    rows = admin_usage.parse_cost_response(payload)
    assert len(rows) == 1
    assert rows[0]["amount_cents"] == 1234.5
    assert rows[0]["model"] == "claude-opus-4-8"
    assert rows[0]["currency"] == "USD"


def test_parse_cost_bad_amount_is_zero():
    payload = {"data": [{"starting_at": "2026-06-01T00:00:00Z",
                         "results": [{"amount": None}]}]}
    rows = admin_usage.parse_cost_response(payload)
    assert rows[0]["amount_cents"] == 0.0
