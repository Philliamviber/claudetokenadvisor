"""
Tests for backend/parser.py and backend/pricing.py using synthetic JSONL fixtures.
No real transcripts or API secrets are referenced here.
"""
import json
import sqlite3
import tempfile
from pathlib import Path

import pytest

# ── Pricing / cost computation ────────────────────────────────────────────────

from backend.pricing import compute_turn_cost, compute_turn_cost_from_usage


FIXTURE_DIR = Path(__file__).parent / "fixtures"


# Hand-computed reference values (USD):
#   cost = (input * rate_in + output * rate_out + cache_read * rate_cr
#           + cache_5m * rate_cw5m + cache_1h * rate_cw1h) / 1_000_000
#
# claude-sonnet-4-6: input=3.00, output=15.00, cr=0.30, cw5m=3.75, cw1h=6.00
# claude-opus-4-8:   input=5.00, output=25.00, cr=0.50, cw5m=6.25, cw1h=10.00
# claude-haiku-4-5:  input=1.00, output=5.00,  cr=0.10, cw5m=1.25, cw1h=2.00


class TestComputeTurnCost:
    def test_sonnet_input_output_only(self):
        # (1000*3 + 500*15) / 1e6 = (3000+7500)/1e6 = 0.0000105 ... wait
        # Actually: 1000 * 3.00 / 1e6 = 0.003 and 500 * 15.00 / 1e6 = 0.0075
        # total = 0.0105
        cost = compute_turn_cost("claude-sonnet-4-6", input_tokens=1000, output_tokens=500)
        assert cost == pytest.approx(0.0105, rel=1e-6)

    def test_opus_input_output_only(self):
        # 2000 * 5.00 / 1e6 = 0.01 + 1000 * 25.00 / 1e6 = 0.025 => 0.035
        cost = compute_turn_cost("claude-opus-4-8", input_tokens=2000, output_tokens=1000)
        assert cost == pytest.approx(0.035, rel=1e-6)

    def test_haiku_input_output_only(self):
        # 500 * 1.00 / 1e6 = 0.0005 + 200 * 5.00 / 1e6 = 0.001 => 0.0015
        cost = compute_turn_cost("claude-haiku-4-5", input_tokens=500, output_tokens=200)
        assert cost == pytest.approx(0.0015, rel=1e-6)

    def test_sonnet_with_cache_read(self):
        # 0 input + 0 output + 1000 cache_read * 0.30 / 1e6 = 0.0003
        cost = compute_turn_cost("claude-sonnet-4-6", cache_read_input_tokens=1000)
        assert cost == pytest.approx(0.0003, rel=1e-6)

    def test_opus_full_cache_mix(self):
        # input=100, output=200, cache_read=500, cache_5m=1000, cache_1h=2000
        # = (100*5 + 200*25 + 500*0.5 + 1000*6.25 + 2000*10) / 1e6
        # = (500 + 5000 + 250 + 6250 + 20000) / 1e6
        # = 32000 / 1e6
        # = 0.032
        cost = compute_turn_cost(
            "claude-opus-4-8",
            input_tokens=100,
            output_tokens=200,
            cache_read_input_tokens=500,
            ephemeral_5m_input_tokens=1000,
            ephemeral_1h_input_tokens=2000,
        )
        assert cost == pytest.approx(0.032, rel=1e-6)

    def test_haiku_cache_write_1h(self):
        # 300 * 2.00 / 1e6 = 0.0006
        cost = compute_turn_cost("claude-haiku-4-5", ephemeral_1h_input_tokens=300)
        assert cost == pytest.approx(0.0006, rel=1e-6)

    def test_unknown_model_returns_none(self):
        cost = compute_turn_cost("claude-nonexistent-99", input_tokens=1000, output_tokens=500)
        assert cost is None

    def test_zero_tokens_returns_zero(self):
        cost = compute_turn_cost("claude-sonnet-4-6")
        assert cost == pytest.approx(0.0, abs=1e-12)

    def test_compute_from_usage_dict(self):
        usage = {
            "input_tokens": 1000,
            "output_tokens": 500,
            "cache_read_input_tokens": 0,
            "cache_creation": {},
        }
        cost = compute_turn_cost_from_usage("claude-sonnet-4-6", usage)
        assert cost == pytest.approx(0.0105, rel=1e-6)

    def test_compute_from_usage_dict_with_cache(self):
        usage = {
            "input_tokens": 100,
            "output_tokens": 200,
            "cache_read_input_tokens": 500,
            "cache_creation": {
                "ephemeral_5m_input_tokens": 1000,
                "ephemeral_1h_input_tokens": 2000,
            },
        }
        cost = compute_turn_cost_from_usage("claude-opus-4-8", usage)
        assert cost == pytest.approx(0.032, rel=1e-6)


# ── Parser line parsing ───────────────────────────────────────────────────────

from backend.parser import _parse_line, _extract_user_text


class TestExtractUserText:
    def test_string_content(self):
        assert _extract_user_text("hello world") == "hello world"

    def test_list_content_text_blocks(self):
        content = [
            {"type": "text", "text": "First"},
            {"type": "text", "text": "Second"},
        ]
        result = _extract_user_text(content)
        assert "First" in result
        assert "Second" in result

    def test_list_content_skips_tool_result(self):
        content = [
            {"type": "text", "text": "Keep this"},
            {"type": "tool_result", "content": "skip this"},
        ]
        result = _extract_user_text(content)
        assert "Keep this" in result
        assert "skip this" not in result

    def test_empty_list_returns_empty(self):
        assert _extract_user_text([]) == ""

    def test_non_string_non_list_returns_empty(self):
        assert _extract_user_text(None) == ""
        assert _extract_user_text(42) == ""


class TestParseLine:
    def _make_assistant_line(
        self, uuid="asst-001", session="sess-001", model="claude-sonnet-4-6",
        input_tokens=10, output_tokens=5
    ) -> str:
        obj = {
            "type": "assistant",
            "uuid": uuid,
            "sessionId": session,
            "timestamp": "2026-06-01T10:00:00Z",
            "message": {
                "model": model,
                "usage": {
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "cache_read_input_tokens": 0,
                    "cache_creation": {},
                },
            },
        }
        return json.dumps(obj)

    def _make_user_line(self, uuid="user-001", session="sess-001", content="hello") -> str:
        return json.dumps({
            "type": "user",
            "uuid": uuid,
            "sessionId": session,
            "timestamp": "2026-06-01T10:00:00Z",
            "message": {"content": content},
        })

    def test_empty_line_returns_none(self):
        assert _parse_line("", "test.jsonl") is None
        assert _parse_line("   ", "test.jsonl") is None

    def test_malformed_json_returns_none(self):
        assert _parse_line("{not valid json", "test.jsonl") is None

    def test_unknown_event_type_returns_none(self):
        line = json.dumps({"type": "tool_use", "uuid": "x", "sessionId": "y"})
        assert _parse_line(line, "test.jsonl") is None

    def test_missing_uuid_returns_none(self):
        line = json.dumps({"type": "user", "sessionId": "s", "message": {"content": "hi"}})
        assert _parse_line(line, "test.jsonl") is None

    def test_assistant_turn_parsed(self):
        line = self._make_assistant_line()
        result = _parse_line(line, "test.jsonl")
        assert result is not None
        assert result["event_type"] == "assistant"
        assert result["model"] == "claude-sonnet-4-6"
        assert result["input_tokens"] == 10
        assert result["output_tokens"] == 5
        assert result["uuid"] == "asst-001"
        assert result["session_id"] == "sess-001"

    def test_assistant_turn_cost_computed(self):
        # 10 * 3.00 / 1e6 = 0.00003 + 5 * 15.00 / 1e6 = 0.000075 => 0.000105
        line = self._make_assistant_line(input_tokens=10, output_tokens=5)
        result = _parse_line(line, "test.jsonl")
        assert result["notional_cost"] == pytest.approx(0.000105, rel=1e-5)

    def test_user_turn_parsed(self):
        line = self._make_user_line(content="What is 2+2?")
        result = _parse_line(line, "test.jsonl")
        assert result is not None
        assert result["event_type"] == "user"
        assert result["notional_cost"] is None
        assert result["user_text"] == "What is 2+2?"

    def test_user_turn_no_content_has_no_user_text(self):
        line = json.dumps({
            "type": "user",
            "uuid": "u-001",
            "sessionId": "s",
            "timestamp": "2026-06-01T10:00:00Z",
            "message": {},
        })
        result = _parse_line(line, "test.jsonl")
        assert result is not None
        assert result["user_text"] is None

    def test_assistant_unknown_model_cost_is_none(self):
        line = self._make_assistant_line(model="claude-unknown-99")
        result = _parse_line(line, "test.jsonl")
        assert result is not None
        assert result["notional_cost"] is None

    def test_summary_type_accepted(self):
        line = json.dumps({
            "type": "summary",
            "uuid": "sum-001",
            "sessionId": "sess-001",
            "timestamp": "2026-06-01T10:00:00Z",
            "message": {},
        })
        result = _parse_line(line, "test.jsonl")
        assert result is not None
        assert result["event_type"] == "summary"

    def test_system_type_accepted(self):
        line = json.dumps({
            "type": "system",
            "uuid": "sys-001",
            "sessionId": "sess-001",
            "timestamp": "2026-06-01T10:00:00Z",
            "message": {},
        })
        result = _parse_line(line, "test.jsonl")
        assert result is not None
        assert result["event_type"] == "system"

    def test_requestid_used_as_uuid_fallback(self):
        # When uuid is absent but requestId is present, requestId fills uuid
        line = json.dumps({
            "type": "assistant",
            "requestId": "req-fallback",
            "sessionId": "sess-001",
            "timestamp": "2026-06-01T10:00:00Z",
            "message": {"model": "claude-sonnet-4-6", "usage": {"input_tokens": 5, "output_tokens": 2}},
        })
        result = _parse_line(line, "test.jsonl")
        assert result is not None
        assert result["uuid"] == "req-fallback"

    def test_is_sidechain_flag(self):
        line = json.dumps({
            "type": "user",
            "uuid": "sc-001",
            "sessionId": "sess-001",
            "isSidechain": True,
            "timestamp": "2026-06-01T10:00:00Z",
            "message": {"content": "sub-task"},
        })
        result = _parse_line(line, "test.jsonl")
        assert result["is_sidechain"] == 1

    def test_sidechain_false_by_default(self):
        line = self._make_user_line()
        result = _parse_line(line, "test.jsonl")
        assert result["is_sidechain"] == 0


# ── Fixture file round-trip: parse real fixture JSONL ─────────────────────────

class TestFixtureRoundTrip:
    """Verify synthetic fixtures parse without errors and yield expected counts."""

    def _parse_fixture(self, filename: str) -> list[dict]:
        path = FIXTURE_DIR / filename
        results = []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                parsed = _parse_line(line, str(path))
                if parsed:
                    results.append(parsed)
        return results

    def test_session_simple_yields_four_events(self):
        events = self._parse_fixture("session_simple.jsonl")
        assert len(events) == 4

    def test_session_simple_assistant_costs(self):
        events = self._parse_fixture("session_simple.jsonl")
        assistant_events = [e for e in events if e["event_type"] == "assistant"]
        assert len(assistant_events) == 2
        # Both should have non-None cost (known model)
        for ev in assistant_events:
            assert ev["notional_cost"] is not None
            assert ev["notional_cost"] >= 0.0

    def test_session_cache_first_assistant_cost(self):
        # asst-cache-001: opus, input=100, output=200, cr=500, cw5m=1000, cw1h=2000
        # = (100*5 + 200*25 + 500*0.5 + 1000*6.25 + 2000*10) / 1e6
        # = (500 + 5000 + 250 + 6250 + 20000) / 1e6 = 0.032
        events = self._parse_fixture("session_cache.jsonl")
        opus_events = [e for e in events if e.get("model") == "claude-opus-4-8"]
        assert len(opus_events) == 1
        assert opus_events[0]["notional_cost"] == pytest.approx(0.032, rel=1e-5)

    def test_session_cache_haiku_cost(self):
        # asst-cache-002: haiku, input=50, output=30, cr=200
        # = (50*1 + 30*5 + 200*0.1) / 1e6 = (50 + 150 + 20) / 1e6 = 0.00022
        events = self._parse_fixture("session_cache.jsonl")
        haiku_events = [e for e in events if e.get("model") == "claude-haiku-4-5"]
        assert len(haiku_events) == 1
        assert haiku_events[0]["notional_cost"] == pytest.approx(0.00022, rel=1e-5)

    def test_session_malformed_skips_bad_lines(self):
        events = self._parse_fixture("session_malformed.jsonl")
        # Should get: 1 assistant, 1 summary.
        # - "this is not json" → skipped
        # - "unknown_type" → skipped
        # - user with no uuid → skipped
        # - summary → accepted
        assert len(events) == 2
        types = {e["event_type"] for e in events}
        assert "assistant" in types
        assert "summary" in types

    def test_no_real_secrets_in_fixtures(self):
        """Smoke-check that fixtures contain no API key patterns."""
        import re
        key_pattern = re.compile(r"sk-ant-[A-Za-z0-9\-_]{10,}")
        for fixture_file in FIXTURE_DIR.glob("*.jsonl"):
            content = fixture_file.read_text(encoding="utf-8")
            assert not key_pattern.search(content), (
                f"Possible API key found in fixture {fixture_file.name}"
            )
