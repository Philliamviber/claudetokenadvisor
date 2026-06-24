"""
Tests for PR10: Weekly + Session Burn Forecast (C1, CTA-015).

Acceptance:
- Projected weekly % + four time-to-threshold values render.
- Plain-English recommendation emitted.
- With caps unknown: absolute totals + reset countdown, no fake %.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

import pytest

from backend.forecast import (
    _hours_to_threshold,
    compute_model_forecast,
    compute_weekly_forecast,
    next_weekly_reset_utc,
)


# ---------------------------------------------------------------------------
# next_weekly_reset_utc
# ---------------------------------------------------------------------------

class TestNextWeeklyResetUtc:
    def test_monday_gives_next_monday(self):
        monday = datetime(2026, 6, 22, 12, 0, 0, tzinfo=timezone.utc)  # Monday
        reset = next_weekly_reset_utc(monday)
        assert reset.weekday() == 0  # Monday
        assert reset > monday
        assert reset == datetime(2026, 6, 29, 0, 0, 0, tzinfo=timezone.utc)

    def test_wednesday_gives_next_monday(self):
        wednesday = datetime(2026, 6, 24, 9, 30, 0, tzinfo=timezone.utc)  # Wednesday
        reset = next_weekly_reset_utc(wednesday)
        assert reset == datetime(2026, 6, 29, 0, 0, 0, tzinfo=timezone.utc)

    def test_sunday_gives_next_day_monday(self):
        sunday = datetime(2026, 6, 28, 23, 59, 0, tzinfo=timezone.utc)  # Sunday
        reset = next_weekly_reset_utc(sunday)
        assert reset == datetime(2026, 6, 29, 0, 0, 0, tzinfo=timezone.utc)

    def test_reset_is_midnight_utc(self):
        now = datetime(2026, 6, 25, 15, 0, 0, tzinfo=timezone.utc)
        reset = next_weekly_reset_utc(now)
        assert reset.hour == 0
        assert reset.minute == 0
        assert reset.second == 0


# ---------------------------------------------------------------------------
# _hours_to_threshold
# ---------------------------------------------------------------------------

class TestHoursToThreshold:
    def test_already_exceeded_returns_zero(self):
        h = _hours_to_threshold(900_000, 1_000_000, 80, rate_per_hour=10_000, hours_to_reset=100)
        assert h == 0.0

    def test_exactly_at_threshold_returns_zero(self):
        h = _hours_to_threshold(800_000, 1_000_000, 80, rate_per_hour=10_000, hours_to_reset=100)
        assert h == 0.0

    def test_zero_rate_not_exceeded_returns_none(self):
        h = _hours_to_threshold(400_000, 1_000_000, 50, rate_per_hour=0.0, hours_to_reset=100)
        assert h is None

    def test_basic_calculation(self):
        # cap=1_000_000, 50% = 500_000; current=400_000 → need 100_000 more @ 10_000/h = 10h
        h = _hours_to_threshold(400_000, 1_000_000, 50, rate_per_hour=10_000, hours_to_reset=100)
        assert h == pytest.approx(10.0, rel=1e-3)

    def test_capped_at_hours_to_reset(self):
        # Would take 200h but only 50h to reset
        h = _hours_to_threshold(0, 1_000_000, 100, rate_per_hour=5_000, hours_to_reset=50)
        assert h == 50.0


# ---------------------------------------------------------------------------
# compute_model_forecast
# ---------------------------------------------------------------------------

class TestComputeModelForecast:
    _NOW = datetime(2026, 6, 24, 12, 0, 0, tzinfo=timezone.utc)

    def test_pct_computed_when_cap_known(self):
        result = compute_model_forecast(
            "claude-sonnet-4-6",
            weekly_tokens=1_000_000,
            cap_tokens=5_000_000,
            rate_per_hour=50_000,
            hours_to_reset=48,
            now=self._NOW,
        )
        assert result["weekly_pct"] == pytest.approx(20.0)
        # projected = 1_000_000 + 50_000 * 48 = 3_400_000 → 68%
        assert result["projected_pct"] == pytest.approx(68.0)
        assert result["time_to_50pct"] is not None  # not exceeded, reachable
        assert result["time_to_100pct"] == self._NOW.isoformat()[:10] + "T" or result["time_to_100pct"] is not None

    def test_no_pct_when_cap_unknown(self):
        result = compute_model_forecast(
            "claude-sonnet-4-6",
            weekly_tokens=500_000,
            cap_tokens=None,
            rate_per_hour=10_000,
            hours_to_reset=72,
            now=self._NOW,
        )
        assert result["weekly_pct"] is None
        assert result["projected_pct"] is None
        assert result["time_to_50pct"] is None
        assert result["time_to_80pct"] is None
        assert result["time_to_90pct"] is None
        assert result["time_to_100pct"] is None

    def test_already_at_50pct_threshold_shows_exceeded(self):
        result = compute_model_forecast(
            "claude-opus-4-8",
            weekly_tokens=500_000,
            cap_tokens=1_000_000,
            rate_per_hour=1_000,
            hours_to_reset=100,
            now=self._NOW,
        )
        assert result["time_to_50pct"] == "exceeded"
        assert result["time_to_100pct"] != "exceeded"  # not yet at 100%

    def test_projected_total_uses_rate_and_hours(self):
        result = compute_model_forecast(
            "claude-haiku-4-5",
            weekly_tokens=200_000,
            cap_tokens=20_000_000,
            rate_per_hour=8_000,
            hours_to_reset=24,
            now=self._NOW,
        )
        assert result["projected_total_tokens"] == 200_000 + int(8_000 * 24)


# ---------------------------------------------------------------------------
# compute_weekly_forecast — integration
# ---------------------------------------------------------------------------

class TestComputeWeeklyForecast:
    _NOW = datetime(2026, 6, 24, 8, 0, 0, tzinfo=timezone.utc)
    _RESET_AT = "2026-06-29T00:00:00+00:00"

    def _base(self, **overrides):
        defaults = dict(
            weekly_tokens_by_model={"claude-sonnet-4-6": 1_000_000},
            rate_per_hour_by_model={"claude-sonnet-4-6": 10_000},
            caps_by_model={"claude-sonnet-4-6": 5_000_000},
            caps_known=True,
            hours_to_reset=116.0,  # ~4.8 days
            reset_at=self._RESET_AT,
            now=self._NOW,
        )
        defaults.update(overrides)
        return compute_weekly_forecast(**defaults)

    def test_by_model_populated(self):
        result = self._base()
        assert len(result["by_model"]) == 1
        assert result["by_model"][0]["model"] == "claude-sonnet-4-6"

    def test_aggregate_totals(self):
        result = self._base()
        agg = result["aggregate"]
        assert agg["weekly_tokens"] == 1_000_000
        assert agg["rate_per_hour"] == pytest.approx(10_000)
        expected_projected = 1_000_000 + int(10_000 * 116.0)
        assert agg["projected_total_tokens"] == expected_projected

    def test_caps_known_false_no_fake_pct(self):
        result = self._base(
            caps_known=False,
            caps_by_model={},
        )
        for row in result["by_model"]:
            assert row["weekly_pct"] is None
            assert row["projected_pct"] is None
            assert row["time_to_50pct"] is None
        assert result["caps_known"] is False

    def test_advice_rendered(self):
        result = self._base()
        assert isinstance(result["advice"], str)
        assert len(result["advice"]) > 10

    def test_severity_warning_at_high_projected(self):
        # 4_000_000 current + 10_000 * 116 = 5_160_000 → 103% of 5_000_000
        result = self._base(weekly_tokens_by_model={"claude-sonnet-4-6": 4_000_000})
        assert result["severity"] in ("warning", "critical")

    def test_severity_critical_above_95pct(self):
        # high enough to push projected_pct > 95
        result = self._base(
            weekly_tokens_by_model={"claude-sonnet-4-6": 4_500_000},
            rate_per_hour_by_model={"claude-sonnet-4-6": 10_000},
        )
        assert result["severity"] == "critical"
        assert "stop" in result["advice"].lower()

    def test_severity_ok_when_low_usage(self):
        result = self._base(
            weekly_tokens_by_model={"claude-sonnet-4-6": 100_000},
            rate_per_hour_by_model={"claude-sonnet-4-6": 100},
        )
        assert result["severity"] == "ok"

    def test_caps_unknown_advice_mentions_absolute_tokens(self):
        result = self._base(
            caps_known=False,
            caps_by_model={},
        )
        assert "1,000,000" in result["advice"] or "tokens" in result["advice"]

    def test_four_threshold_keys_present(self):
        result = self._base()
        row = result["by_model"][0]
        for pct in (50, 80, 90, 100):
            assert f"time_to_{pct}pct" in row

    def test_no_usage_empty_dict(self):
        result = compute_weekly_forecast(
            weekly_tokens_by_model={},
            rate_per_hour_by_model={},
            caps_by_model={},
            caps_known=True,
            hours_to_reset=100,
            reset_at=self._RESET_AT,
            now=self._NOW,
        )
        assert result["by_model"] == []
        assert result["aggregate"]["weekly_tokens"] == 0
        assert result["severity"] == "ok"

    def test_multi_model_worst_pct_used_for_severity(self):
        result = compute_weekly_forecast(
            weekly_tokens_by_model={
                "claude-sonnet-4-6": 100_000,       # low usage
                "claude-opus-4-8": 450_000,          # near cap (90%)
            },
            rate_per_hour_by_model={
                "claude-sonnet-4-6": 100,
                "claude-opus-4-8": 5_000,
            },
            caps_by_model={
                "claude-sonnet-4-6": 5_000_000,
                "claude-opus-4-8": 500_000,
            },
            caps_known=True,
            hours_to_reset=10,
            reset_at=self._RESET_AT,
            now=self._NOW,
        )
        # opus projected: 450_000 + 5_000*10 = 500_000 → exactly 100% → critical
        assert result["severity"] == "critical"

    def test_reset_fields_propagated(self):
        result = self._base(hours_to_reset=42.5, reset_at="2026-06-30T00:00:00+00:00")
        assert result["hours_to_reset"] == pytest.approx(42.5, rel=1e-3)
        assert result["reset_at"] == "2026-06-30T00:00:00+00:00"


# ---------------------------------------------------------------------------
# No network calls
# ---------------------------------------------------------------------------

class TestNoNetworkCalls:
    def test_forecast_imports_no_network_libraries(self):
        import backend.forecast as fm
        from pathlib import Path
        source = Path(fm.__file__).read_text(encoding="utf-8")
        for lib in ("anthropic", "requests", "httpx", "urllib3", "aiohttp", "http.client"):
            assert lib not in source, f"forecast.py must not import {lib!r}"
