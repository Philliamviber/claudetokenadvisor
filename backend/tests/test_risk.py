"""
Tests for PR11: Session Risk Score (C2, CTA-016) — available factors.

Acceptance:
- Each threshold band pinned by tests (Low/Medium/High/Critical).
- label + top factors + recommendation render correctly.
- partial_signals=True until PR17 (always True in this PR).
- Module makes zero network calls.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.risk import (
    WEIGHT_CONTEXT,
    WEIGHT_COST_NO_CHANGE,
    WEIGHT_ERRORS,
    WEIGHT_FANOUT,
    WEIGHT_WEEKLY_PCT,
    _context_component,
    _fanout_component,
    _weekly_pct_component,
    compute_session_risk,
    score_label,
)


# ---------------------------------------------------------------------------
# Zero-network-call assertion
# ---------------------------------------------------------------------------

class TestNoNetworkCalls:
    def test_risk_imports_no_network_libraries(self):
        """risk.py must not reference any network/HTTP library."""
        import backend.risk as risk_mod
        source = Path(risk_mod.__file__).read_text(encoding="utf-8")
        for lib in ["anthropic", "requests", "httpx", "urllib3", "aiohttp", "http.client"]:
            assert lib not in source, f"risk.py must not import {lib!r}"


# ---------------------------------------------------------------------------
# score_label — each threshold band pinned
# ---------------------------------------------------------------------------

class TestScoreLabel:
    def test_score_0_is_low(self):
        assert score_label(0) == "low"

    def test_score_24_is_low(self):
        assert score_label(24) == "low"

    def test_score_25_is_medium(self):
        assert score_label(25) == "medium"

    def test_score_49_is_medium(self):
        assert score_label(49) == "medium"

    def test_score_50_is_high(self):
        assert score_label(50) == "high"

    def test_score_74_is_high(self):
        assert score_label(74) == "high"

    def test_score_75_is_critical(self):
        assert score_label(75) == "critical"

    def test_score_100_is_critical(self):
        assert score_label(100) == "critical"


# ---------------------------------------------------------------------------
# _context_component — factor mapping
# ---------------------------------------------------------------------------

class TestContextComponent:
    def test_zero(self):
        assert _context_component(0) == 0

    def test_below_50k(self):
        assert _context_component(49_999) == 0

    def test_at_50k(self):
        assert _context_component(50_000) == 6

    def test_between_50k_and_100k(self):
        assert _context_component(75_000) == 6

    def test_at_100k(self):
        assert _context_component(100_000) == 15

    def test_between_100k_and_150k(self):
        assert _context_component(125_000) == 15

    def test_at_150k(self):
        assert _context_component(150_000) == 22

    def test_between_150k_and_180k(self):
        assert _context_component(165_000) == 22

    def test_at_180k(self):
        assert _context_component(180_000) == 30

    def test_above_180k(self):
        assert _context_component(200_000) == 30

    def test_max_equals_weight(self):
        assert _context_component(180_000) == WEIGHT_CONTEXT


# ---------------------------------------------------------------------------
# _fanout_component — factor mapping
# ---------------------------------------------------------------------------

class TestFanoutComponent:
    def test_zero(self):
        assert _fanout_component(0) == 0

    def test_one(self):
        assert _fanout_component(1) == 8

    def test_two(self):
        assert _fanout_component(2) == 8

    def test_three(self):
        assert _fanout_component(3) == 16

    def test_five(self):
        assert _fanout_component(5) == 16

    def test_six(self):
        assert _fanout_component(6) == 25

    def test_above_six(self):
        assert _fanout_component(10) == 25

    def test_max_equals_weight(self):
        assert _fanout_component(6) == WEIGHT_FANOUT


# ---------------------------------------------------------------------------
# _weekly_pct_component — factor mapping
# ---------------------------------------------------------------------------

class TestWeeklyPctComponent:
    def test_none_returns_zero(self):
        assert _weekly_pct_component(None) == 0

    def test_zero_returns_zero(self):
        assert _weekly_pct_component(0.0) == 0

    def test_below_50_returns_zero(self):
        assert _weekly_pct_component(49.9) == 0

    def test_at_50_returns_4(self):
        assert _weekly_pct_component(50.0) == 4

    def test_at_79_returns_4(self):
        assert _weekly_pct_component(79.9) == 4

    def test_at_80_returns_7(self):
        assert _weekly_pct_component(80.0) == 7

    def test_at_94_returns_7(self):
        assert _weekly_pct_component(94.9) == 7

    def test_at_95_returns_10(self):
        assert _weekly_pct_component(95.0) == 10

    def test_at_100_returns_10(self):
        assert _weekly_pct_component(100.0) == 10

    def test_max_equals_weight(self):
        assert _weekly_pct_component(100.0) == WEIGHT_WEEKLY_PCT


# ---------------------------------------------------------------------------
# Weight constants
# ---------------------------------------------------------------------------

class TestWeights:
    def test_all_five_weights_sum_to_100(self):
        total = (
            WEIGHT_CONTEXT
            + WEIGHT_FANOUT
            + WEIGHT_ERRORS
            + WEIGHT_COST_NO_CHANGE
            + WEIGHT_WEEKLY_PCT
        )
        assert total == 100


# ---------------------------------------------------------------------------
# compute_session_risk — output shape and band coverage
# ---------------------------------------------------------------------------

class TestComputeSessionRisk:
    def test_all_zero_gives_score_zero_and_low(self):
        result = compute_session_risk(
            peak_context_tokens=0,
            max_subagent_fanout=0,
            weekly_pct=None,
        )
        assert result["score"] == 0
        assert result["level"] == "low"

    def test_partial_signals_always_true(self):
        result = compute_session_risk()
        assert result["partial_signals"] is True

    def test_required_keys_present(self):
        result = compute_session_risk()
        for key in ("session_id", "score", "level", "partial_signals", "factors", "recommendation"):
            assert key in result, f"Missing key: {key}"

    def test_session_id_propagated(self):
        result = compute_session_risk(session_id="sess-abc")
        assert result["session_id"] == "sess-abc"

    def test_none_session_id(self):
        result = compute_session_risk()
        assert result["session_id"] is None

    # --- Threshold band: Low (0–24) ---

    def test_low_band_all_zeros(self):
        result = compute_session_risk()
        assert result["score"] == 0
        assert result["level"] == "low"

    def test_low_band_small_context(self):
        result = compute_session_risk(
            peak_context_tokens=30_000,
            max_subagent_fanout=0,
            weekly_pct=None,
        )
        assert result["score"] < 25
        assert result["level"] == "low"

    def test_low_band_recommendation(self):
        result = compute_session_risk(peak_context_tokens=0)
        assert result["level"] == "low"
        assert "Continue" in result["recommendation"]

    # --- Threshold band: Medium (25–49) ---

    def test_medium_band_score_27(self):
        """context=100k (15) + fanout=1 (8) + weekly=50% (4) = 27."""
        result = compute_session_risk(
            peak_context_tokens=100_000,
            max_subagent_fanout=1,
            weekly_pct=50.0,
        )
        assert result["score"] == 27
        assert result["level"] == "medium"

    def test_medium_band_score_38(self):
        """context=100k (15) + fanout=3 (16) + weekly=80% (7) = 38."""
        result = compute_session_risk(
            peak_context_tokens=100_000,
            max_subagent_fanout=3,
            weekly_pct=80.0,
        )
        assert result["score"] == 38
        assert result["level"] == "medium"

    def test_medium_band_recommendation(self):
        result = compute_session_risk(
            peak_context_tokens=100_000,
            max_subagent_fanout=1,
            weekly_pct=50.0,
        )
        assert result["level"] == "medium"
        assert "Monitor" in result["recommendation"]

    # --- Threshold band: High (50–74) ---

    def test_high_band_score_55(self):
        """context=180k (30) + fanout=6 (25) + weekly=None (0) = 55."""
        result = compute_session_risk(
            peak_context_tokens=180_000,
            max_subagent_fanout=6,
            weekly_pct=None,
        )
        assert result["score"] == 55
        assert result["level"] == "high"

    def test_high_band_score_57(self):
        """context=150k (22) + fanout=6 (25) + weekly=95% (10) = 57."""
        result = compute_session_risk(
            peak_context_tokens=150_000,
            max_subagent_fanout=6,
            weekly_pct=95.0,
        )
        assert result["score"] == 57
        assert result["level"] == "high"

    def test_high_band_recommendation(self):
        result = compute_session_risk(
            peak_context_tokens=180_000,
            max_subagent_fanout=6,
        )
        assert result["level"] == "high"
        assert "Act soon" in result["recommendation"]

    # --- Max score with partial signals ---

    def test_max_available_score_is_65(self):
        """context=180k (30) + fanout=6+ (25) + weekly=95%+ (10) = 65."""
        result = compute_session_risk(
            peak_context_tokens=200_000,
            max_subagent_fanout=10,
            weekly_pct=100.0,
        )
        assert result["score"] == 65
        assert result["level"] == "high"

    def test_critical_not_reachable_with_partial_signals(self):
        """Critical (≥75) requires the deferred error/cost factors from PR17."""
        result = compute_session_risk(
            peak_context_tokens=200_000,
            max_subagent_fanout=10,
            weekly_pct=100.0,
        )
        assert result["score"] <= 65
        assert result["level"] != "critical"

    # --- Factors list structure ---

    def test_factors_list_has_five_entries(self):
        result = compute_session_risk()
        assert len(result["factors"]) == 5

    def test_deferred_factors_have_zero_contribution_and_available_false(self):
        result = compute_session_risk(
            peak_context_tokens=180_000,
            max_subagent_fanout=6,
            weekly_pct=100.0,
        )
        deferred = [f for f in result["factors"] if not f["available"]]
        assert len(deferred) == 2
        for f in deferred:
            assert f["contribution"] == 0

    def test_deferred_factor_names(self):
        result = compute_session_risk()
        deferred_names = {f["name"] for f in result["factors"] if not f["available"]}
        assert "repeated_errors" in deferred_names
        assert "cost_since_last_change" in deferred_names

    def test_deferred_weights(self):
        result = compute_session_risk()
        weights = {f["name"]: f["weight"] for f in result["factors"]}
        assert weights["repeated_errors"] == WEIGHT_ERRORS
        assert weights["cost_since_last_change"] == WEIGHT_COST_NO_CHANGE

    def test_factors_sorted_by_contribution_desc(self):
        result = compute_session_risk(
            peak_context_tokens=180_000,
            max_subagent_fanout=6,
            weekly_pct=100.0,
        )
        contribs = [f["contribution"] for f in result["factors"]]
        assert contribs == sorted(contribs, reverse=True)

    def test_factor_weights_sum_to_100(self):
        result = compute_session_risk()
        total = sum(f["weight"] for f in result["factors"])
        assert total == 100

    def test_score_equals_sum_of_contributions(self):
        result = compute_session_risk(
            peak_context_tokens=100_000,
            max_subagent_fanout=3,
            weekly_pct=80.0,
        )
        computed = sum(f["contribution"] for f in result["factors"])
        assert result["score"] == computed

    def test_score_additive_hand_computed(self):
        """context=100k (15) + fanout=3 (16) + weekly=80% (7) = 38."""
        result = compute_session_risk(
            peak_context_tokens=100_000,
            max_subagent_fanout=3,
            weekly_pct=80.0,
        )
        assert result["score"] == 38

    def test_no_inputs_is_valid(self):
        result = compute_session_risk()
        assert result["score"] == 0
        assert result["level"] == "low"


# ---------------------------------------------------------------------------
# rule_session_risk — advisor integration (emits Recommendation)
# ---------------------------------------------------------------------------

class TestRuleSessionRisk:
    def test_low_returns_none(self):
        from backend.advisor import rule_session_risk
        result = rule_session_risk(peak_context_tokens=0)
        assert result is None

    def test_zero_inputs_returns_none(self):
        from backend.advisor import rule_session_risk
        assert rule_session_risk() is None

    def test_medium_returns_warning_recommendation(self):
        from backend.advisor import rule_session_risk
        rec = rule_session_risk(
            session_id="sess-medium",
            peak_context_tokens=100_000,
            max_subagent_fanout=1,
            weekly_pct=50.0,
        )
        assert rec is not None
        assert rec["severity"] == "warning"
        assert rec["type"] == "session_risk_score"
        assert rec["session_id"] == "sess-medium"

    def test_high_returns_warning(self):
        from backend.advisor import rule_session_risk
        rec = rule_session_risk(
            session_id="sess-high",
            peak_context_tokens=180_000,
            max_subagent_fanout=6,
        )
        assert rec is not None
        assert rec["severity"] == "warning"
        assert rec["type"] == "session_risk_score"

    def test_evidence_contains_score_level_and_partial_signals(self):
        from backend.advisor import rule_session_risk
        rec = rule_session_risk(
            peak_context_tokens=180_000,
            max_subagent_fanout=6,
        )
        assert rec is not None
        ev = json.loads(rec["evidence"])
        assert "score" in ev
        assert "level" in ev
        assert ev["level"] == "high"
        assert "partial_signals" in ev
        assert ev["partial_signals"] is True

    def test_evidence_contains_factors(self):
        from backend.advisor import rule_session_risk
        rec = rule_session_risk(peak_context_tokens=180_000)
        assert rec is not None
        ev = json.loads(rec["evidence"])
        assert "factors" in ev
        assert len(ev["factors"]) == 5

    def test_required_recommendation_keys_present(self):
        from backend.advisor import rule_session_risk
        rec = rule_session_risk(
            peak_context_tokens=180_000,
            max_subagent_fanout=6,
        )
        assert rec is not None
        for key in ("severity", "type", "message", "reason", "evidence",
                    "suggested_action", "estimated_benefit"):
            assert key in rec, f"Missing key: {key}"

    def test_reason_contains_partial_signals_note(self):
        from backend.advisor import rule_session_risk
        rec = rule_session_risk(peak_context_tokens=180_000, max_subagent_fanout=6)
        assert rec is not None
        assert "partial" in rec["reason"].lower()

    def test_session_id_none_when_not_provided(self):
        from backend.advisor import rule_session_risk
        rec = rule_session_risk(peak_context_tokens=180_000, max_subagent_fanout=6)
        assert rec is not None
        assert rec["session_id"] is None
