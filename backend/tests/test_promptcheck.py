"""
Tests for FR-004/FR-005: prompt encoding and truncation checks.

Mojibake test strings use explicit \\xNN / \\uNNNN escapes to avoid editor
normalization of multi-byte character sequences.
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

from backend.promptcheck import scan_encoding, scan_truncation, run_safety_checks

# ── shared mojibake fixtures (Latin-1 misread UTF-8) ─────────────────────────
# e-acute U+00E9 -> UTF-8 bytes C3 A9 -> Latin-1: U+00C3 U+00A9
_E_ACUTE_MOJIBAKE = "\xc3\xa9"
# e-grave U+00E8 -> UTF-8 bytes C3 A8 -> Latin-1: U+00C3 U+00A8
_E_GRAVE_MOJIBAKE = "\xc3\xa8"
# a-umlaut U+00E4 -> UTF-8 bytes C3 A4 -> Latin-1: U+00C3 U+00A4
_A_UMLAUT_MOJIBAKE = "\xc3\xa4"


# ── scan_encoding ─────────────────────────────────────────────────────────────

class TestScanEncoding:
    def test_clean_text_yields_zero(self):
        result = scan_encoding("Hello, this is a clean ASCII prompt.")
        assert result["encoding_warning_count"] == 0
        assert result["locations"] == []
        assert result["would_block"] is False

    def test_replacement_char_detected(self):
        result = scan_encoding("Some text � here")
        assert result["encoding_warning_count"] >= 1
        assert any(loc["kind"] == "replacement_char (U+FFFD)" for loc in result["locations"])

    def test_mojibake_e_accent_detected(self):
        # "\xc3\xa9" is the two-char mojibake sequence for e-acute
        result = scan_encoding("voil" + _E_ACUTE_MOJIBAKE + " le probl" + _E_GRAVE_MOJIBAKE + "me")
        assert result["encoding_warning_count"] > 0

    def test_mojibake_exceeds_block_threshold(self):
        # Three mojibake hits should hit the would_block threshold (>=3)
        text = "el" + _E_ACUTE_MOJIBAKE + "ment voil" + _E_ACUTE_MOJIBAKE + " probl" + _E_GRAVE_MOJIBAKE + "me"
        result = scan_encoding(text)
        assert result["encoding_warning_count"] >= 3
        assert result["would_block"] is True

    def test_ascii_safe_preview_is_ascii(self):
        result = scan_encoding("abc � def")
        assert result["ascii_safe_preview"].encode("ascii")

    def test_multiple_replacement_chars_counted(self):
        result = scan_encoding("� � �")
        assert result["encoding_warning_count"] >= 3
        assert result["would_block"] is True

    def test_empty_string(self):
        result = scan_encoding("")
        assert result["encoding_warning_count"] == 0
        assert result["would_block"] is False

    def test_locations_have_required_keys(self):
        result = scan_encoding("Some � char here")
        assert result["encoding_warning_count"] >= 1
        loc = result["locations"][0]
        assert "pos" in loc
        assert "kind" in loc
        assert "preview" in loc


# ── scan_truncation ───────────────────────────────────────────────────────────

class TestScanTruncation:
    def test_clean_complete_prompt_zero_score(self):
        result = scan_truncation("Please refactor this function to use list comprehensions.")
        assert result["truncation_score"] == 0.0
        assert result["would_block"] is False

    def test_dangling_conjunction_flagged(self):
        result = scan_truncation("I need you to do this task and")
        assert result["truncation_score"] >= 0.5
        assert result["would_block"] is True
        assert result["suspicious_line"] is not None
        assert "conjunction" in (result["blocking_reason"] or "").lower()

    def test_dangling_comma_flagged(self):
        result = scan_truncation("Use the following approach,")
        assert result["truncation_score"] >= 0.5
        assert result["would_block"] is True

    def test_dangling_open_paren_flagged(self):
        result = scan_truncation("Call this method with parameters (")
        assert result["truncation_score"] >= 0.5
        assert result["would_block"] is True

    def test_unbalanced_code_fence_flagged(self):
        text = "Here is code:\n```python\nprint('hello')\n"
        result = scan_truncation(text)
        assert result["truncation_score"] >= 0.4
        assert result["blocking_reason"] is not None

    def test_balanced_code_fence_ok(self):
        text = "Here is code:\n```python\nprint('hello')\n```"
        result = scan_truncation(text)
        assert result["truncation_score"] < 0.5

    def test_empty_string(self):
        result = scan_truncation("")
        assert result["truncation_score"] == 0.0
        assert result["would_block"] is False

    def test_none_safe(self):
        result = scan_truncation(None)  # type: ignore[arg-type]
        assert result["truncation_score"] == 0.0

    def test_mid_sentence_truncation(self):
        result = scan_truncation("The quick brown fox jumped over the")
        assert result["truncation_score"] >= 0.5
        assert result["would_block"] is True

    def test_complete_bullet_list_ok(self):
        text = "Steps:\n- Do this\n- Then that\n- Finally finish"
        result = scan_truncation(text)
        assert result["truncation_score"] < 0.5

    def test_result_has_required_keys(self):
        result = scan_truncation("test")
        assert "truncation_score" in result
        assert "suspicious_line" in result
        assert "blocking_reason" in result
        assert "would_block" in result


# ── run_safety_checks ─────────────────────────────────────────────────────────

class TestRunSafetyChecks:
    def test_clean_text(self):
        result = run_safety_checks("This is a clean prompt.")
        assert result["encoding"]["encoding_warning_count"] == 0
        assert result["truncation"]["truncation_score"] == 0.0
        assert result["would_block"] is False

    def test_mojibake_text_would_block(self):
        # Three C3-series mojibake hits to exceed threshold
        text = (
            "voil" + _E_ACUTE_MOJIBAKE
            + " el" + _E_ACUTE_MOJIBAKE
            + "ment probl" + _E_GRAVE_MOJIBAKE + "me"
        )
        result = run_safety_checks(text)
        assert result["encoding"]["encoding_warning_count"] >= 3
        assert result["would_block"] is True

    def test_replacement_chars_would_block(self):
        result = run_safety_checks("� � � truncated")
        assert result["encoding"]["would_block"] is True
        assert result["would_block"] is True

    def test_truncated_text_would_block(self):
        result = run_safety_checks("Please make sure to include the")
        assert result["truncation"]["would_block"] is True
        assert result["would_block"] is True

    def test_none_input(self):
        result = run_safety_checks(None)  # type: ignore[arg-type]
        assert result["would_block"] is False

    def test_combined_result_structure(self):
        result = run_safety_checks("clean prompt text here.")
        assert "encoding" in result
        assert "truncation" in result
        assert "would_block" in result


# ── API route tests ───────────────────────────────────────────────────────────

import backend.db as _db_module


@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(_db_module, "DB_PATH", tmp_path / "test_pc.db")
    _db_module.init_db()
    yield tmp_path / "test_pc.db"


@pytest.fixture()
def client(tmp_db):
    from backend.api import app

    @asynccontextmanager
    async def _noop(a):
        yield

    app.router.lifespan_context = _noop

    with TestClient(app, raise_server_exceptions=True) as c:
        yield c


@pytest.fixture()
def seeded_db(tmp_db):
    """Insert two prompts: one truncated, one with mojibake chars."""
    conn = _db_module.get_conn()
    mojibake_text = "voil" + _E_ACUTE_MOJIBAKE + " el" + _E_ACUTE_MOJIBAKE + "ment probl" + _E_GRAVE_MOJIBAKE + "me"
    conn.execute(
        """
        INSERT INTO prompts (
            prompt_uuid, session_id, timestamp, model,
            total_input_tokens, total_output_tokens,
            total_cache_read_tokens, total_cache_write_5m_tokens,
            total_cache_write_1h_tokens, subagent_input_tokens,
            subagent_output_tokens, notional_cost, user_text
        ) VALUES (
            'pc-prompt-001', 'sess-pc', '2026-01-01T00:00:00Z', 'claude-sonnet-4-6',
            100, 50, 0, 0, 0, 0, 0, 0.001,
            'Please help me with this task and'
        )
        """
    )
    conn.execute(
        """
        INSERT INTO prompts (
            prompt_uuid, session_id, timestamp, model,
            total_input_tokens, total_output_tokens,
            total_cache_read_tokens, total_cache_write_5m_tokens,
            total_cache_write_1h_tokens, subagent_input_tokens,
            subagent_output_tokens, notional_cost, user_text
        ) VALUES (
            'pc-prompt-002', 'sess-pc', '2026-01-01T00:01:00Z', 'claude-sonnet-4-6',
            100, 50, 0, 0, 0, 0, 0, 0.001,
            ?
        )
        """,
        (mojibake_text,),
    )
    conn.commit()
    conn.close()


class TestSafetyRoutes:
    def test_safety_route_returns_required_keys(self, client, seeded_db):
        resp = client.get("/prompts/pc-prompt-001/safety")
        assert resp.status_code == 200
        data = resp.json()
        assert "encoding" in data
        assert "truncation" in data
        assert "would_block" in data
        assert "prompt_uuid" in data

    def test_safety_route_truncated_prompt_would_block(self, client, seeded_db):
        resp = client.get("/prompts/pc-prompt-001/safety")
        assert resp.status_code == 200
        data = resp.json()
        assert data["truncation"]["would_block"] is True
        assert data["would_block"] is True

    def test_safety_route_mojibake_encoding_flag(self, client, seeded_db):
        resp = client.get("/prompts/pc-prompt-002/safety")
        assert resp.status_code == 200
        data = resp.json()
        assert data["encoding"]["encoding_warning_count"] > 0

    def test_safety_route_404_for_unknown_prompt(self, client, seeded_db):
        resp = client.get("/prompts/does-not-exist/safety")
        assert resp.status_code == 404

    def test_safety_summary_route(self, client, seeded_db):
        client.get("/prompts/pc-prompt-001/safety")
        client.get("/prompts/pc-prompt-002/safety")

        resp = client.get("/prompts/safety/summary")
        assert resp.status_code == 200
        data = resp.json()
        assert "total_scanned" in data
        assert data["total_scanned"] >= 1
        assert "encoding_flagged" in data
        assert "truncation_flagged" in data
        assert "thresholds" in data
