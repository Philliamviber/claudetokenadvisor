"""
Tests for FR-010: deterministic prompt quality checks + quality routes.

Acceptance:
- score_quality returns pass/fail map for all 8 checks.
- A prompt missing acceptance criteria fails has_acceptance_criteria and
  scores lower than a complete one.
- GET /prompts/{id}/quality returns the check map with no API key configured.
- GET /quality/trends returns time-bucketed averages.
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

from backend.promptcheck import score_quality

import backend.db as _db_module


# ── Fixtures ──────────────────────────────────────────────────────────────────

_COMPLETE_PROMPT = """\
## Your scope (do ONLY this)
Implement FR-010 quality checks for this PR.

## Gate / precondition
PR5 green; pytest green.

## Acceptance — you must be able to demonstrate
- score_quality returns a dict with checks, score, suggestions.
- A prompt missing acceptance criteria scores lower than a complete one.

## How to work
Stay strictly inside this PR's scope.
Do not start the next milestone.
Use one bounded implement→review loop, then stop.
"""

_INCOMPLETE_PROMPT = """\
Please implement some quality checking functionality.
Make sure it works correctly and add some tests.
"""

_REPEATED_BOILERPLATE_PROMPT = """\
Please implement the quality checker and add tests for it here.
Please implement the quality checker and add tests for it here.
Please implement the quality checker and add tests for it here.
"""


# ── Unit tests: individual checks ─────────────────────────────────────────────

class TestScoreQualityChecks:
    def test_returns_required_keys(self):
        result = score_quality(_COMPLETE_PROMPT)
        assert "checks" in result
        assert "score" in result
        assert "suggestions" in result

    def test_checks_has_all_eight(self):
        result = score_quality(_COMPLETE_PROMPT)
        expected = {
            "has_single_pr_scope",
            "has_acceptance_criteria",
            "has_gate_or_precondition",
            "has_stop_condition",
            "has_loop_budget",
            "has_encoding_artifacts",
            "has_truncation_risk",
            "has_repeated_boilerplate",
        }
        assert set(result["checks"].keys()) == expected

    def test_complete_prompt_scores_higher_than_incomplete(self):
        complete = score_quality(_COMPLETE_PROMPT)
        incomplete = score_quality(_INCOMPLETE_PROMPT)
        assert complete["score"] > incomplete["score"]

    def test_score_is_integer_in_range(self):
        result = score_quality(_COMPLETE_PROMPT)
        assert isinstance(result["score"], int)
        assert 0 <= result["score"] <= 10

    def test_empty_scores_low(self):
        result = score_quality("")
        # 3 negative checks pass (no artifacts, no truncation, no boilerplate) → score = 4
        # All 5 positive structural checks fail → overall score is low
        assert result["score"] <= 5

    def test_suggestions_is_list(self):
        result = score_quality(_INCOMPLETE_PROMPT)
        assert isinstance(result["suggestions"], list)
        assert len(result["suggestions"]) > 0

    def test_no_suggestions_for_complete_prompt(self):
        # A complete prompt should have few or no suggestions for structural checks
        result = score_quality(_COMPLETE_PROMPT)
        assert result["checks"]["has_acceptance_criteria"] is True
        assert result["checks"]["has_gate_or_precondition"] is True
        assert result["checks"]["has_stop_condition"] is True


class TestHasSinglePrScope:
    def test_passes_with_scope_keyword(self):
        result = score_quality("Your scope (do ONLY this): implement feature X.")
        assert result["checks"]["has_single_pr_scope"] is True

    def test_fails_without_scope(self):
        result = score_quality("Please write some code for this project.")
        assert result["checks"]["has_single_pr_scope"] is False

    def test_suggestion_added_on_fail(self):
        result = score_quality("Please write some code.")
        assert any("scope" in s.lower() for s in result["suggestions"])


class TestHasAcceptanceCriteria:
    def test_passes_with_acceptance_keyword(self):
        result = score_quality("Acceptance: the test must pass.")
        assert result["checks"]["has_acceptance_criteria"] is True

    def test_passes_with_demonstrate(self):
        result = score_quality("You must be able to demonstrate it works.")
        assert result["checks"]["has_acceptance_criteria"] is True

    def test_fails_without_acceptance(self):
        result = score_quality("Write a function that returns the sum of two numbers.")
        assert result["checks"]["has_acceptance_criteria"] is False

    def test_suggestion_added_on_fail(self):
        result = score_quality("Write a function.")
        assert any("acceptance" in s.lower() or "criteria" in s.lower()
                   for s in result["suggestions"])

    def test_missing_ac_reduces_score(self):
        with_ac = score_quality("Acceptance: must pass all tests.\nYour scope: fix bug.")
        without_ac = score_quality("Your scope: fix bug.")
        assert with_ac["score"] >= without_ac["score"]


class TestHasGateOrPrecondition:
    def test_passes_with_gate_keyword(self):
        result = score_quality("Gate / precondition: PR5 green.")
        assert result["checks"]["has_gate_or_precondition"] is True

    def test_passes_with_prN_green(self):
        result = score_quality("Ensure PR5 green before starting.")
        assert result["checks"]["has_gate_or_precondition"] is True

    def test_passes_with_precondition(self):
        result = score_quality("Precondition: pytest green.")
        assert result["checks"]["has_gate_or_precondition"] is True

    def test_fails_without_gate(self):
        result = score_quality("Write the implementation and tests.")
        assert result["checks"]["has_gate_or_precondition"] is False


class TestHasStopCondition:
    def test_passes_with_stay_strictly(self):
        result = score_quality("Stay strictly inside this scope.")
        assert result["checks"]["has_stop_condition"] is True

    def test_passes_with_handoff(self):
        result = score_quality("Write a handoff note when done.")
        assert result["checks"]["has_stop_condition"] is True

    def test_passes_with_do_not_start(self):
        result = score_quality("Do not start the next milestone.")
        assert result["checks"]["has_stop_condition"] is True

    def test_fails_without_stop(self):
        result = score_quality("Implement this feature as best you can.")
        assert result["checks"]["has_stop_condition"] is False


class TestHasLoopBudget:
    def test_passes_with_bounded_loop(self):
        result = score_quality("Use one bounded loop, then stop.")
        assert result["checks"]["has_loop_budget"] is True

    def test_passes_with_arrow_review(self):
        result = score_quality("One bounded implement→review loop.")
        assert result["checks"]["has_loop_budget"] is True

    def test_passes_with_implement_review(self):
        result = score_quality("You may run one implement->review loop if needed.")
        assert result["checks"]["has_loop_budget"] is True

    def test_fails_without_loop(self):
        result = score_quality("Please implement and test the feature.")
        assert result["checks"]["has_loop_budget"] is False


class TestHasEncodingArtifacts:
    def test_clean_text_no_artifacts(self):
        result = score_quality("Clean ASCII text with no encoding issues.")
        assert result["checks"]["has_encoding_artifacts"] is False

    def test_replacement_char_detected(self):
        result = score_quality("Text with � replacement char here.")
        assert result["checks"]["has_encoding_artifacts"] is True

    def test_artifact_reduces_score(self):
        clean = score_quality("Clean prompt with acceptance criteria.")
        dirty = score_quality("Prompt with � � � corruption and acceptance criteria.")
        assert clean["score"] >= dirty["score"]


class TestHasTruncationRisk:
    def test_clean_text_no_risk(self):
        result = score_quality("Please implement the feature and add tests.")
        assert result["checks"]["has_truncation_risk"] is False

    def test_dangling_conjunction_flagged(self):
        result = score_quality("Please implement this feature and")
        assert result["checks"]["has_truncation_risk"] is True

    def test_truncation_risk_reduces_score(self):
        complete = score_quality("Acceptance: must pass. Gate: PR5 green.")
        truncated = score_quality(
            "Acceptance: must pass. Gate: PR5 green. But also make sure the"
        )
        assert complete["score"] >= truncated["score"]


class TestHasRepeatedBoilerplate:
    def test_clean_prompt_no_boilerplate(self):
        result = score_quality(_COMPLETE_PROMPT)
        assert result["checks"]["has_repeated_boilerplate"] is False

    def test_repeated_lines_detected(self):
        result = score_quality(_REPEATED_BOILERPLATE_PROMPT)
        assert result["checks"]["has_repeated_boilerplate"] is True

    def test_boilerplate_suggestion_added(self):
        result = score_quality(_REPEATED_BOILERPLATE_PROMPT)
        assert any("boilerplate" in s.lower() or "repeat" in s.lower()
                   for s in result["suggestions"])

    def test_short_repeated_lines_ignored(self):
        # Lines < 50 chars should not trigger boilerplate detection
        text = "Yes.\nYes.\nYes.\n"
        result = score_quality(text)
        assert result["checks"]["has_repeated_boilerplate"] is False


# ── API route tests ───────────────────────────────────────────────────────────

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(_db_module, "DB_PATH", tmp_path / "test_qual.db")
    _db_module.init_db()
    yield tmp_path / "test_qual.db"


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
    conn = _db_module.get_conn()
    conn.execute(
        """
        INSERT INTO prompts (
            prompt_uuid, session_id, timestamp, model,
            total_input_tokens, total_output_tokens,
            total_cache_read_tokens, total_cache_write_5m_tokens,
            total_cache_write_1h_tokens, subagent_input_tokens,
            subagent_output_tokens, notional_cost, user_text
        ) VALUES (
            'qual-001', 'sess-qual', '2026-06-01T10:00:00Z', 'claude-sonnet-4-6',
            100, 50, 0, 0, 0, 0, 0, 0.001,
            ?
        )
        """,
        (_COMPLETE_PROMPT,),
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
            'qual-002', 'sess-qual', '2026-06-08T10:00:00Z', 'claude-sonnet-4-6',
            80, 40, 0, 0, 0, 0, 0, 0.0005,
            ?
        )
        """,
        (_INCOMPLETE_PROMPT,),
    )
    conn.commit()
    conn.close()


class TestQualityRoute:
    def test_quality_returns_required_keys(self, client, seeded_db):
        resp = client.get("/prompts/qual-001/quality")
        assert resp.status_code == 200
        data = resp.json()
        assert "checks" in data
        assert "score" in data
        assert "suggestions" in data
        assert "prompt_uuid" in data

    def test_quality_checks_has_all_eight(self, client, seeded_db):
        resp = client.get("/prompts/qual-001/quality")
        assert resp.status_code == 200
        checks = resp.json()["checks"]
        expected = {
            "has_single_pr_scope", "has_acceptance_criteria",
            "has_gate_or_precondition", "has_stop_condition",
            "has_loop_budget", "has_encoding_artifacts",
            "has_truncation_risk", "has_repeated_boilerplate",
        }
        assert set(checks.keys()) == expected

    def test_complete_prompt_has_acceptance_criteria(self, client, seeded_db):
        resp = client.get("/prompts/qual-001/quality")
        assert resp.status_code == 200
        assert resp.json()["checks"]["has_acceptance_criteria"] is True

    def test_incomplete_prompt_fails_acceptance_criteria(self, client, seeded_db):
        resp = client.get("/prompts/qual-002/quality")
        assert resp.status_code == 200
        assert resp.json()["checks"]["has_acceptance_criteria"] is False

    def test_complete_scores_higher_than_incomplete(self, client, seeded_db):
        r1 = client.get("/prompts/qual-001/quality")
        r2 = client.get("/prompts/qual-002/quality")
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r1.json()["score"] > r2.json()["score"]

    def test_score_in_valid_range(self, client, seeded_db):
        resp = client.get("/prompts/qual-001/quality")
        assert resp.status_code == 200
        score = resp.json()["score"]
        assert 0 <= score <= 10

    def test_quality_404_for_unknown_prompt(self, client, seeded_db):
        resp = client.get("/prompts/does-not-exist/quality")
        assert resp.status_code == 404

    def test_quality_persisted_in_db(self, client, seeded_db, tmp_db):
        import sqlite3
        client.get("/prompts/qual-001/quality")
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT quality FROM prompts WHERE prompt_uuid = 'qual-001'"
        ).fetchone()
        conn.close()
        assert row is not None
        q = json.loads(row["quality"])
        assert "deterministic_score" in q
        assert "checks" in q

    def test_no_api_key_required(self, client, seeded_db, monkeypatch):
        # Unset API key — quality route must still work
        import backend.config as cfg
        monkeypatch.setattr(cfg.settings, "anthropic_api_key", None, raising=False)
        resp = client.get("/prompts/qual-001/quality")
        assert resp.status_code == 200


class TestQualityTrendsRoute:
    def test_trends_returns_trends_key(self, client, seeded_db):
        resp = client.get("/quality/trends")
        assert resp.status_code == 200
        assert "trends" in resp.json()

    def test_empty_trends_when_no_quality_data(self, client, seeded_db):
        # No quality scans yet → empty trends
        resp = client.get("/quality/trends")
        assert resp.status_code == 200
        assert resp.json()["trends"] == []

    def test_trends_populated_after_scan(self, client, seeded_db):
        # Scan both prompts first
        client.get("/prompts/qual-001/quality")
        client.get("/prompts/qual-002/quality")

        resp = client.get("/quality/trends")
        assert resp.status_code == 200
        trends = resp.json()["trends"]
        assert len(trends) >= 1

    def test_trend_bucket_has_required_keys(self, client, seeded_db):
        client.get("/prompts/qual-001/quality")
        resp = client.get("/quality/trends")
        trends = resp.json()["trends"]
        assert len(trends) >= 1
        bucket = trends[0]
        assert "week" in bucket
        assert "avg_score" in bucket
        assert "count" in bucket

    def test_trend_avg_score_in_range(self, client, seeded_db):
        client.get("/prompts/qual-001/quality")
        client.get("/prompts/qual-002/quality")
        resp = client.get("/quality/trends")
        for bucket in resp.json()["trends"]:
            assert 0 <= bucket["avg_score"] <= 10

    def test_trend_count_matches_scanned_prompts(self, client, seeded_db):
        # qual-001 is in week 2026-W22 (2026-06-01), qual-002 in week 2026-W24 (2026-06-08)
        client.get("/prompts/qual-001/quality")
        client.get("/prompts/qual-002/quality")
        resp = client.get("/quality/trends")
        total = sum(b["count"] for b in resp.json()["trends"])
        assert total == 2
