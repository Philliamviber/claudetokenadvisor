"""
Tests for PR8: Context Bloat Tracker (C3) + Compact/Clear/Split engine (C4).

Acceptance:
- Series has correct band crossings at 50k/100k/150k/180k.
- Cost-growth ratio computed correctly.
- compact fires at 150k≤peak<180k; clear_too_large at ≥180k.
- clear_on_context_change fires on repo/branch switch at high context (≥100k).
- split_recommended fires when ≥3 distinct non-unknown task types detected from branches.
- compute_compact_clear_split_verdict returns highest-priority verdict.
- _infer_task_type maps branch prefixes correctly.
"""
from __future__ import annotations

import json
from typing import Optional

import pytest

from backend.advisor import (
    CONTEXT_BANDS,
    _infer_task_type,
    compute_compact_clear_split_verdict,
    compute_context_series,
    rule_clear_on_context_change,
    rule_clear_too_large,
    rule_compact,
    rule_split_on_task_types,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _event(ts: str, context: Optional[int], cost: Optional[float] = None) -> dict:
    return {"timestamp": ts, "context_tokens_estimate": context, "notional_cost": cost}


# ---------------------------------------------------------------------------
# compute_context_series — structure
# ---------------------------------------------------------------------------

class TestComputeContextSeriesStructure:
    def test_empty_input_returns_empty_series(self):
        result = compute_context_series([])
        assert result["series"] == []
        assert result["peak_context_tokens"] is None
        assert result["current_context_tokens"] is None
        assert result["cost_growth_ratio"] is None

    def test_all_none_context_returns_empty_series(self):
        events = [_event("2026-01-01T00:00:00Z", None), _event("2026-01-01T01:00:00Z", None)]
        result = compute_context_series(events)
        assert result["series"] == []

    def test_series_sorted_by_timestamp(self):
        events = [
            _event("2026-01-01T02:00:00Z", 30_000),
            _event("2026-01-01T01:00:00Z", 10_000),
            _event("2026-01-01T03:00:00Z", 60_000),
        ]
        result = compute_context_series(events)
        tokens = [pt["context_tokens"] for pt in result["series"]]
        assert tokens == [10_000, 30_000, 60_000]

    def test_series_items_have_required_keys(self):
        events = [_event("2026-01-01T00:00:00Z", 20_000, 0.01)]
        result = compute_context_series(events)
        pt = result["series"][0]
        assert "timestamp" in pt
        assert "context_tokens" in pt
        assert "notional_cost" in pt

    def test_peak_and_current_correct(self):
        events = [
            _event("2026-01-01T00:00:00Z", 10_000),
            _event("2026-01-01T01:00:00Z", 80_000),
            _event("2026-01-01T02:00:00Z", 60_000),
        ]
        result = compute_context_series(events)
        assert result["peak_context_tokens"] == 80_000
        assert result["current_context_tokens"] == 60_000

    def test_all_bands_present_in_crossings(self):
        result = compute_context_series([_event("2026-01-01T00:00:00Z", 10_000)])
        for band in CONTEXT_BANDS:
            assert band in result["band_crossings"]


# ---------------------------------------------------------------------------
# compute_context_series — band crossings
# ---------------------------------------------------------------------------

class TestBandCrossings:
    def test_no_band_crossed_when_below_50k(self):
        events = [_event("2026-01-01T00:00:00Z", 40_000)]
        crossings = compute_context_series(events)["band_crossings"]
        assert all(v is None for v in crossings.values())

    def test_50k_crossing_detected(self):
        events = [
            _event("2026-01-01T00:00:00Z", 30_000),
            _event("2026-01-01T01:00:00Z", 55_000),
        ]
        crossings = compute_context_series(events)["band_crossings"]
        assert crossings[50_000] == "2026-01-01T01:00:00Z"
        assert crossings[100_000] is None

    def test_100k_crossing_detected(self):
        events = [
            _event("2026-01-01T00:00:00Z", 60_000),
            _event("2026-01-01T01:00:00Z", 110_000),
        ]
        crossings = compute_context_series(events)["band_crossings"]
        assert crossings[50_000] == "2026-01-01T00:00:00Z"
        assert crossings[100_000] == "2026-01-01T01:00:00Z"
        assert crossings[150_000] is None

    def test_150k_crossing_detected(self):
        events = [_event("2026-01-01T00:00:00Z", 155_000)]
        crossings = compute_context_series(events)["band_crossings"]
        assert crossings[150_000] == "2026-01-01T00:00:00Z"
        assert crossings[180_000] is None

    def test_180k_crossing_detected(self):
        events = [_event("2026-01-01T00:00:00Z", 185_000)]
        crossings = compute_context_series(events)["band_crossings"]
        assert crossings[50_000] == "2026-01-01T00:00:00Z"
        assert crossings[100_000] == "2026-01-01T00:00:00Z"
        assert crossings[150_000] == "2026-01-01T00:00:00Z"
        assert crossings[180_000] == "2026-01-01T00:00:00Z"

    def test_first_crossing_is_earliest_timestamp(self):
        """Band crossing must be the FIRST point at or above the threshold."""
        events = [
            _event("2026-01-01T00:00:00Z", 160_000),
            _event("2026-01-01T01:00:00Z", 170_000),
        ]
        crossings = compute_context_series(events)["band_crossings"]
        assert crossings[150_000] == "2026-01-01T00:00:00Z"

    def test_exact_band_value_crosses(self):
        events = [_event("2026-01-01T00:00:00Z", 100_000)]
        crossings = compute_context_series(events)["band_crossings"]
        assert crossings[100_000] == "2026-01-01T00:00:00Z"


# ---------------------------------------------------------------------------
# compute_context_series — cost-growth ratio
# ---------------------------------------------------------------------------

class TestCostGrowthRatio:
    def test_single_event_returns_none(self):
        events = [_event("2026-01-01T00:00:00Z", 20_000, 0.01)]
        assert compute_context_series(events)["cost_growth_ratio"] is None

    def test_two_events_computes_ratio(self):
        events = [
            _event("2026-01-01T00:00:00Z", 10_000, 0.01),
            _event("2026-01-01T01:00:00Z", 50_000, 0.03),
        ]
        result = compute_context_series(events)
        # first half = [0.01], last half = [0.03]; ratio = 0.03/0.01 = 3.0
        assert result["cost_growth_ratio"] == pytest.approx(3.0, rel=1e-2)

    def test_ratio_is_one_when_cost_unchanged(self):
        events = [
            _event("2026-01-01T00:00:00Z", 10_000, 0.05),
            _event("2026-01-01T01:00:00Z", 20_000, 0.05),
        ]
        result = compute_context_series(events)
        assert result["cost_growth_ratio"] == pytest.approx(1.0, rel=1e-2)

    def test_ratio_none_when_first_half_mean_zero(self):
        events = [
            _event("2026-01-01T00:00:00Z", 10_000, 0.0),
            _event("2026-01-01T01:00:00Z", 50_000, 0.05),
        ]
        result = compute_context_series(events)
        assert result["cost_growth_ratio"] is None

    def test_ratio_none_when_no_cost_data(self):
        events = [
            _event("2026-01-01T00:00:00Z", 10_000, None),
            _event("2026-01-01T01:00:00Z", 50_000, None),
        ]
        result = compute_context_series(events)
        assert result["cost_growth_ratio"] is None

    def test_six_events_uses_halves(self):
        # costs: 1, 1, 1, 3, 3, 3 → first half mean = 1, last half mean = 3, ratio = 3.0
        events = [
            _event(f"2026-01-01T0{i}:00:00Z", 10_000 * (i + 1), float(1 if i < 3 else 3))
            for i in range(6)
        ]
        result = compute_context_series(events)
        assert result["cost_growth_ratio"] == pytest.approx(3.0, rel=1e-2)


# ---------------------------------------------------------------------------
# _infer_task_type
# ---------------------------------------------------------------------------

class TestInferTaskType:
    @pytest.mark.parametrize("branch,expected", [
        ("fix/issue-123", "debugging"),
        ("bugfix/crash", "debugging"),
        ("hotfix/oops", "debugging"),
        ("bug/thing", "debugging"),
        ("feat/new-widget", "implementation"),
        ("feature/auth", "implementation"),
        ("add/endpoint", "implementation"),
        ("refactor/cleanup", "implementation"),
        ("perf/faster", "implementation"),
        ("docs/readme", "documentation"),
        ("doc/api", "documentation"),
        ("test/unit", "testing"),
        ("tests/coverage", "testing"),
        ("chore/deps", "automation"),
        ("ci/lint", "automation"),
        ("release/v2", "release"),
        ("security/audit", "security_review"),
        ("sec/patch", "security_review"),
        ("random/thing", "unknown"),
        ("main", "unknown"),
        ("", "unknown"),
    ])
    def test_branch_prefix_classification(self, branch, expected):
        assert _infer_task_type(branch) == expected


# ---------------------------------------------------------------------------
# rule_compact
# ---------------------------------------------------------------------------

class TestRuleCompact:
    def test_below_150k_returns_none(self):
        assert rule_compact(149_999) is None

    def test_at_150k_fires(self):
        rec = rule_compact(150_000)
        assert rec is not None
        assert rec["type"] == "compact_recommended"
        assert rec["severity"] == "warning"

    def test_at_179k_fires(self):
        rec = rule_compact(179_999)
        assert rec is not None
        assert rec["type"] == "compact_recommended"

    def test_at_180k_does_not_fire(self):
        # ≥180k is handled by rule_clear_too_large, not rule_compact
        assert rule_compact(180_000) is None

    def test_above_180k_does_not_fire(self):
        assert rule_compact(200_000) is None

    def test_session_id_propagates(self):
        rec = rule_compact(160_000, session_id="s1")
        assert rec is not None
        assert rec["session_id"] == "s1"

    def test_evidence_contains_peak_and_threshold(self):
        rec = rule_compact(160_000)
        assert rec is not None
        ev = json.loads(rec["evidence"])
        assert ev["peak_context_tokens"] == 160_000
        assert ev["threshold"] == 150_000

    def test_required_keys_present(self):
        rec = rule_compact(160_000)
        assert rec is not None
        for key in ("severity", "type", "message", "reason", "evidence",
                    "suggested_action", "estimated_benefit", "session_id"):
            assert key in rec, f"Missing key: {key}"


# ---------------------------------------------------------------------------
# rule_clear_too_large
# ---------------------------------------------------------------------------

class TestRuleClearTooLarge:
    def test_below_180k_returns_none(self):
        assert rule_clear_too_large(179_999) is None

    def test_at_180k_fires(self):
        rec = rule_clear_too_large(180_000)
        assert rec is not None
        assert rec["type"] == "clear_recommended"
        assert rec["severity"] == "critical"

    def test_above_180k_fires(self):
        rec = rule_clear_too_large(250_000)
        assert rec is not None
        assert rec["type"] == "clear_recommended"

    def test_session_id_propagates(self):
        rec = rule_clear_too_large(185_000, session_id="sess-clear")
        assert rec is not None
        assert rec["session_id"] == "sess-clear"

    def test_evidence_contains_peak_and_threshold(self):
        rec = rule_clear_too_large(200_000)
        assert rec is not None
        ev = json.loads(rec["evidence"])
        assert ev["peak_context_tokens"] == 200_000
        assert ev["threshold"] == 180_000


# ---------------------------------------------------------------------------
# rule_clear_on_context_change
# ---------------------------------------------------------------------------

class TestRuleClearOnContextChange:
    def test_below_100k_no_fire_even_with_branch_change(self):
        assert rule_clear_on_context_change(99_999, ["repo"], ["fix/a", "feat/b"]) is None

    def test_at_100k_single_branch_no_fire(self):
        assert rule_clear_on_context_change(100_000, ["repo"], ["main"]) is None

    def test_at_100k_branch_change_fires(self):
        rec = rule_clear_on_context_change(100_000, ["repo"], ["fix/a", "feat/b"])
        assert rec is not None
        assert rec["type"] == "clear_on_context_change"
        assert rec["severity"] == "warning"

    def test_repo_change_fires(self):
        rec = rule_clear_on_context_change(120_000, ["repo-a", "repo-b"], ["main"])
        assert rec is not None
        assert rec["type"] == "clear_on_context_change"

    def test_both_repo_and_branch_change_fires(self):
        rec = rule_clear_on_context_change(130_000, ["r1", "r2"], ["feat/x", "fix/y"])
        assert rec is not None
        ev = json.loads(rec["evidence"])
        assert set(ev["repos"]) == {"r1", "r2"}
        assert set(ev["branches"]) == {"feat/x", "fix/y"}

    def test_empty_repos_and_branches_no_fire(self):
        assert rule_clear_on_context_change(150_000, [], []) is None

    def test_none_values_filtered(self):
        # None or empty string values should not count as real repos/branches
        assert rule_clear_on_context_change(150_000, [None, None], ["", ""]) is None  # type: ignore[list-item]

    def test_session_id_propagates(self):
        rec = rule_clear_on_context_change(110_000, ["r1", "r2"], ["main"], session_id="s9")
        assert rec is not None
        assert rec["session_id"] == "s9"

    def test_required_keys_present(self):
        rec = rule_clear_on_context_change(120_000, ["r1", "r2"], ["main"])
        assert rec is not None
        for key in ("severity", "type", "message", "reason", "evidence",
                    "suggested_action", "estimated_benefit"):
            assert key in rec


# ---------------------------------------------------------------------------
# rule_split_on_task_types
# ---------------------------------------------------------------------------

class TestRuleSplitOnTaskTypes:
    def test_no_branches_no_fire(self):
        assert rule_split_on_task_types([]) is None

    def test_single_branch_no_fire(self):
        assert rule_split_on_task_types(["feat/new"]) is None

    def test_two_task_types_no_fire(self):
        assert rule_split_on_task_types(["feat/new", "fix/bug"]) is None

    def test_three_unknown_branches_no_fire(self):
        # Three branches but all map to 'unknown' — should NOT fire
        assert rule_split_on_task_types(["random-a", "random-b", "random-c"]) is None

    def test_three_known_task_types_fires(self):
        branches = ["feat/auth", "fix/crash", "docs/readme"]
        rec = rule_split_on_task_types(branches)
        assert rec is not None
        assert rec["type"] == "split_recommended"
        assert rec["severity"] == "info"

    def test_four_task_types_fires(self):
        branches = ["feat/auth", "fix/crash", "docs/readme", "test/unit"]
        rec = rule_split_on_task_types(branches)
        assert rec is not None
        task_types = json.loads(rec["evidence"])["task_types"]
        assert len(task_types) >= 3

    def test_duplicate_branches_count_once(self):
        # feat appears twice → only 1 unique task type, plus fix → 2 total → no fire
        assert rule_split_on_task_types(["feat/a", "feat/b", "fix/c"]) is None

    def test_custom_min_task_types(self):
        branches = ["feat/auth", "fix/crash"]  # 2 types
        assert rule_split_on_task_types(branches, min_task_types=2) is not None
        assert rule_split_on_task_types(branches, min_task_types=3) is None

    def test_session_id_propagates(self):
        branches = ["feat/x", "fix/y", "docs/z"]
        rec = rule_split_on_task_types(branches, session_id="s-split")
        assert rec is not None
        assert rec["session_id"] == "s-split"

    def test_evidence_contains_task_types_and_branches(self):
        branches = ["feat/auth", "fix/bug", "docs/readme"]
        rec = rule_split_on_task_types(branches)
        assert rec is not None
        ev = json.loads(rec["evidence"])
        assert "task_types" in ev
        assert "branches" in ev
        assert set(ev["task_types"]) == {"implementation", "debugging", "documentation"}


# ---------------------------------------------------------------------------
# compute_compact_clear_split_verdict — priority ordering
# ---------------------------------------------------------------------------

class TestComputeCompactClearSplitVerdict:
    def test_none_when_all_below_threshold(self):
        result = compute_compact_clear_split_verdict(
            peak_context_tokens=40_000,
            repo_names=["repo"],
            branches=["main"],
        )
        assert result is None

    def test_clear_too_large_wins_over_compact(self):
        # ≥180k → clear_recommended wins even though compact also fires at ≥150k
        rec = compute_compact_clear_split_verdict(
            peak_context_tokens=185_000,
            repo_names=["repo"],
            branches=["main"],
        )
        assert rec is not None
        assert rec["type"] == "clear_recommended"

    def test_compact_wins_when_150k_to_179k(self):
        rec = compute_compact_clear_split_verdict(
            peak_context_tokens=160_000,
            repo_names=["repo"],
            branches=["main"],
        )
        assert rec is not None
        assert rec["type"] == "compact_recommended"

    def test_clear_on_change_wins_over_split(self):
        rec = compute_compact_clear_split_verdict(
            peak_context_tokens=110_000,
            repo_names=["repo-a", "repo-b"],
            branches=["feat/a", "fix/b", "docs/c"],  # 3 task types would fire split
        )
        assert rec is not None
        assert rec["type"] == "clear_on_context_change"

    def test_split_fires_when_no_higher_rule(self):
        rec = compute_compact_clear_split_verdict(
            peak_context_tokens=80_000,      # below 100k → no clear_on_change
            repo_names=["repo"],
            branches=["feat/auth", "fix/bug", "docs/readme"],
        )
        assert rec is not None
        assert rec["type"] == "split_recommended"

    def test_compact_wins_over_split(self):
        rec = compute_compact_clear_split_verdict(
            peak_context_tokens=155_000,
            repo_names=["repo"],
            branches=["feat/auth", "fix/bug", "docs/readme"],
        )
        assert rec is not None
        assert rec["type"] == "compact_recommended"

    def test_session_id_propagates_to_verdict(self):
        rec = compute_compact_clear_split_verdict(
            peak_context_tokens=160_000,
            repo_names=["repo"],
            branches=["main"],
            session_id="sess-verdict",
        )
        assert rec is not None
        assert rec["session_id"] == "sess-verdict"

    def test_continue_implied_when_none_returned(self):
        # Callers treat None as "continue"
        result = compute_compact_clear_split_verdict(
            peak_context_tokens=30_000,
            repo_names=["repo"],
            branches=["main"],
        )
        assert result is None
