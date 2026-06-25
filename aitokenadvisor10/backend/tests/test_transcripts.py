"""Unit tests for the local transcript parser (no DB)."""
import json

from app.sources import transcripts


def test_parse_assistant_line_tokens_and_cost():
    line = json.dumps({
        "type": "assistant",
        "uuid": "u-1",
        "sessionId": "s-1",
        "timestamp": "2026-06-01T00:00:00Z",
        "isSidechain": False,
        "cwd": "/repo",
        "gitBranch": "main",
        "message": {
            "model": "claude-opus-4-8",
            "usage": {
                "input_tokens": 1_000_000,
                "output_tokens": 0,
                "cache_read_input_tokens": 0,
                "cache_creation": {"ephemeral_5m_input_tokens": 0,
                                   "ephemeral_1h_input_tokens": 0},
            },
        },
    })
    ev = transcripts.parse_line(line)
    assert ev is not None
    assert ev["uuid"] == "u-1"
    assert ev["input_tokens"] == 1_000_000
    # 1M input tokens of Opus 4.8 at $5/1M = $5.00 notional
    assert abs(ev["notional_cost"] - 5.0) < 1e-9


def test_parse_skips_user_and_malformed():
    assert transcripts.parse_line(json.dumps({"type": "user", "uuid": "x"})) is None
    assert transcripts.parse_line("not json") is None
    assert transcripts.parse_line("") is None


def test_parse_skips_missing_uuid():
    line = json.dumps({"type": "assistant", "message": {"model": "claude-opus-4-8"}})
    assert transcripts.parse_line(line) is None


def test_unknown_model_has_null_cost():
    line = json.dumps({
        "type": "assistant", "uuid": "u-2",
        "message": {"model": "some-future-model",
                    "usage": {"input_tokens": 10, "output_tokens": 5}},
    })
    ev = transcripts.parse_line(line)
    assert ev is not None
    assert ev["notional_cost"] is None
