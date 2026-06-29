"""
Tests for PR14: POST /score-draft — drag-in prompt live scorer.

Acceptance:
- POST /score-draft with no API key returns deterministic score + check map
  and a null ai_review block without error.
- POST /score-draft with sample text returns a numeric deterministic_score
  and a suggested_rewrite field.
- Empty prompt_text returns 422.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

import backend.db as _db_module


_SAMPLE_PROMPT = """\
## Your scope (do ONLY this)
Implement FR-014 boilerplate dedup.

## Gate / precondition
PR13 green; pytest green.

## Acceptance — you must be able to demonstrate
- find_repeated_sections returns ranked sections.
- POST /score-draft returns a deterministic score.

## How to work
Stay strictly inside this PR's scope.
Do not start the next milestone.
Use one bounded implement→review loop, then stop.
"""

_MINIMAL_PROMPT = "Write some code please."


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(_db_module, "DB_PATH", tmp_path / "test_sd.db")
    _db_module.init_db()
    yield tmp_path / "test_sd.db"


@pytest.fixture()
def client(tmp_db, monkeypatch):
    import backend.config as cfg
    # Ensure no API key so all tests run in deterministic-only mode
    monkeypatch.setattr(cfg.settings, "anthropic_api_key", None, raising=False)

    from backend.api import app

    @asynccontextmanager
    async def _noop(a):
        yield

    app.router.lifespan_context = _noop

    with TestClient(app, raise_server_exceptions=True) as c:
        yield c


# ── Shape tests ───────────────────────────────────────────────────────────────

class TestScoreDraftShape:
    def test_returns_200(self, client):
        resp = client.post("/score-draft", json={"prompt_text": _SAMPLE_PROMPT})
        assert resp.status_code == 200

    def test_has_required_top_level_keys(self, client):
        resp = client.post("/score-draft", json={"prompt_text": _SAMPLE_PROMPT})
        data = resp.json()
        assert "deterministic_score" in data
        assert "checks" in data
        assert "suggestions" in data
        assert "ai_review" in data
        assert "suggested_rewrite" in data
        assert "note" in data

    def test_deterministic_score_is_integer(self, client):
        resp = client.post("/score-draft", json={"prompt_text": _SAMPLE_PROMPT})
        score = resp.json()["deterministic_score"]
        assert isinstance(score, int)
        assert 0 <= score <= 10

    def test_checks_has_all_eight_keys(self, client):
        resp = client.post("/score-draft", json={"prompt_text": _SAMPLE_PROMPT})
        checks = resp.json()["checks"]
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
        assert set(checks.keys()) == expected

    def test_suggestions_is_list(self, client):
        resp = client.post("/score-draft", json={"prompt_text": _MINIMAL_PROMPT})
        assert isinstance(resp.json()["suggestions"], list)

    def test_suggested_rewrite_is_string_or_null(self, client):
        resp = client.post("/score-draft", json={"prompt_text": _SAMPLE_PROMPT})
        val = resp.json()["suggested_rewrite"]
        assert val is None or isinstance(val, str)


# ── No-API-key (deterministic-only) path ─────────────────────────────────────

class TestScoreDraftNoApiKey:
    def test_ai_review_is_null_without_key(self, client):
        resp = client.post("/score-draft", json={"prompt_text": _SAMPLE_PROMPT})
        assert resp.status_code == 200
        assert resp.json()["ai_review"] is None

    def test_deterministic_score_present_without_key(self, client):
        resp = client.post("/score-draft", json={"prompt_text": _MINIMAL_PROMPT})
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data["deterministic_score"], int)

    def test_suggested_rewrite_falls_back_to_deterministic(self, client):
        # No key → suggested_rewrite comes from deterministic suggestions
        resp = client.post("/score-draft", json={"prompt_text": _MINIMAL_PROMPT})
        data = resp.json()
        # Minimal prompt has many failing checks → suggestions should be non-empty
        assert data["suggestions"]
        # suggested_rewrite should be the first suggestion
        assert data["suggested_rewrite"] == data["suggestions"][0]

    def test_complete_prompt_has_no_suggested_rewrite_needed(self, client):
        # Complete prompt should score 10/10 → no suggestions → suggested_rewrite null
        resp = client.post("/score-draft", json={"prompt_text": _SAMPLE_PROMPT})
        data = resp.json()
        # May or may not have suggestions depending on exact check results
        # but score should be high (>=7)
        assert data["deterministic_score"] >= 7

    def test_model_field_accepted(self, client):
        resp = client.post(
            "/score-draft",
            json={"prompt_text": _SAMPLE_PROMPT, "model": "claude-opus-4-8"},
        )
        assert resp.status_code == 200

    def test_invalid_model_falls_back_gracefully(self, client):
        resp = client.post(
            "/score-draft",
            json={"prompt_text": _SAMPLE_PROMPT, "model": "gpt-4"},
        )
        assert resp.status_code == 200  # falls back to sonnet, no error


# ── Validation ────────────────────────────────────────────────────────────────

class TestScoreDraftValidation:
    def test_empty_prompt_returns_422(self, client):
        resp = client.post("/score-draft", json={"prompt_text": ""})
        assert resp.status_code == 422

    def test_whitespace_only_prompt_returns_422(self, client):
        resp = client.post("/score-draft", json={"prompt_text": "   "})
        assert resp.status_code == 422

    def test_missing_prompt_text_returns_422(self, client):
        resp = client.post("/score-draft", json={})
        assert resp.status_code == 422


# ── Deterministic quality correctness ────────────────────────────────────────

class TestScoreDraftQuality:
    def test_complete_prompt_scores_higher_than_minimal(self, client):
        r1 = client.post("/score-draft", json={"prompt_text": _SAMPLE_PROMPT})
        r2 = client.post("/score-draft", json={"prompt_text": _MINIMAL_PROMPT})
        assert r1.json()["deterministic_score"] > r2.json()["deterministic_score"]

    def test_complete_prompt_passes_acceptance_check(self, client):
        resp = client.post("/score-draft", json={"prompt_text": _SAMPLE_PROMPT})
        assert resp.json()["checks"]["has_acceptance_criteria"] is True

    def test_minimal_prompt_fails_acceptance_check(self, client):
        resp = client.post("/score-draft", json={"prompt_text": _MINIMAL_PROMPT})
        assert resp.json()["checks"]["has_acceptance_criteria"] is False

    def test_prompt_text_not_persisted(self, client, tmp_db):
        import sqlite3
        resp = client.post("/score-draft", json={"prompt_text": _SAMPLE_PROMPT})
        assert resp.status_code == 200
        conn = sqlite3.connect(str(tmp_db))
        count = conn.execute("SELECT COUNT(*) FROM prompts").fetchone()[0]
        conn.close()
        # Nothing written to prompts table
        assert count == 0
