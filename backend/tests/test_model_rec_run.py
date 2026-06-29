"""
FR-013: Per-run model recommendation rollup and savings math.

Acceptance:
- A docs PR (branch="docs/readme") on Opus is flagged has_mismatch=True
  with a positive potential_savings_usd.
- TestClient GET /runs/{run_id}/model-recommendations returns per_pr with
  task_type, recommended_model, actual_model, has_mismatch, and a
  run-level potential_savings_usd.
- /model-recommendations/by-task?run_id=... filters to the run's sessions.
"""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

import backend.db as db_module
from backend.db import init_db
from backend.model_rec import (
    get_run_model_recommendations,
    check_model_mismatch,
    TASK_MODEL_RECOMMENDATIONS,
)


# ---------------------------------------------------------------------------
# Minimal in-memory schema (mirrors the tables we touch)
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id              TEXT PRIMARY KEY,
    repo                TEXT,
    branch              TEXT,
    start_time          TEXT,
    end_time            TEXT,
    pr_count            INTEGER,
    total_notional_cost REAL,
    status              TEXT,
    source              TEXT
);

CREATE TABLE IF NOT EXISTS pr_runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id           TEXT,
    pr_number        INTEGER,
    session_id       TEXT,
    repo             TEXT,
    branch           TEXT,
    flag_status      TEXT,
    status           TEXT,
    review_score     INTEGER,
    notional_cost    REAL,
    total_tokens     INTEGER,
    runtime_minutes  REAL,
    loop_count       INTEGER,
    efficiency_score REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_pr_runs_unique ON pr_runs(run_id, pr_number);

CREATE TABLE IF NOT EXISTS events (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid                    TEXT NOT NULL UNIQUE,
    request_id              TEXT,
    session_id              TEXT NOT NULL,
    file_path               TEXT NOT NULL DEFAULT '',
    event_type              TEXT NOT NULL,
    timestamp               TEXT NOT NULL,
    model                   TEXT,
    is_sidechain            INTEGER NOT NULL DEFAULT 0,
    git_branch              TEXT,
    input_tokens            INTEGER DEFAULT 0,
    output_tokens           INTEGER DEFAULT 0,
    cache_read_input_tokens INTEGER DEFAULT 0,
    cache_write_5m_tokens   INTEGER DEFAULT 0,
    cache_write_1h_tokens   INTEGER DEFAULT 0,
    notional_cost           REAL
);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id);

CREATE TABLE IF NOT EXISTS prompts (
    id                           INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_uuid                  TEXT NOT NULL UNIQUE,
    session_id                   TEXT NOT NULL,
    window_id                    TEXT,
    timestamp                    TEXT NOT NULL,
    model                        TEXT,
    total_input_tokens           INTEGER DEFAULT 0,
    total_output_tokens          INTEGER DEFAULT 0,
    total_cache_read_tokens      INTEGER DEFAULT 0,
    total_cache_write_5m_tokens  INTEGER DEFAULT 0,
    total_cache_write_1h_tokens  INTEGER DEFAULT 0,
    subagent_input_tokens        INTEGER DEFAULT 0,
    subagent_output_tokens       INTEGER DEFAULT 0,
    has_subagents                INTEGER DEFAULT 0,
    subagent_fanout              INTEGER DEFAULT 0,
    notional_cost                REAL,
    user_text                    TEXT,
    review_id                    INTEGER,
    quality                      TEXT
);
CREATE INDEX IF NOT EXISTS idx_prompts_session ON prompts(session_id);

CREATE TABLE IF NOT EXISTS task_type_overrides (
    session_id TEXT PRIMARY KEY,
    task_type  TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

_OPUS    = "claude-opus-4-8"
_SONNET  = "claude-sonnet-4-6"
_HAIKU   = "claude-haiku-4-5"


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    conn.commit()
    return conn


def _insert_run(conn, run_id: str, repo: str = "repo"):
    conn.execute(
        "INSERT OR IGNORE INTO runs (run_id, repo, status, source) VALUES (?, ?, 'complete', 'test')",
        (run_id, repo),
    )


def _insert_pr_run(conn, run_id: str, pr_number: int, session_id: str, branch: str):
    conn.execute(
        """
        INSERT OR IGNORE INTO pr_runs
            (run_id, pr_number, session_id, branch, flag_status, status)
        VALUES (?, ?, ?, ?, 'GREEN', 'success')
        """,
        (run_id, pr_number, session_id, branch),
    )


def _insert_event(
    conn,
    uuid: str,
    session_id: str,
    model: str,
    *,
    input_tokens: int = 100_000,
    output_tokens: int = 20_000,
):
    conn.execute(
        """
        INSERT OR IGNORE INTO events
            (uuid, session_id, event_type, timestamp, model, input_tokens, output_tokens)
        VALUES (?, ?, 'assistant', '2026-01-01T00:00:00', ?, ?, ?)
        """,
        (uuid, session_id, model, input_tokens, output_tokens),
    )


def _insert_prompt(
    conn,
    prompt_uuid: str,
    session_id: str,
    *,
    input_tokens: int = 100_000,
    output_tokens: int = 20_000,
):
    conn.execute(
        """
        INSERT OR IGNORE INTO prompts
            (prompt_uuid, session_id, timestamp, total_input_tokens, total_output_tokens)
        VALUES (?, ?, '2026-01-01T00:00:00', ?, ?)
        """,
        (prompt_uuid, session_id, input_tokens, output_tokens),
    )


# ---------------------------------------------------------------------------
# Unit: check_model_mismatch (sanity)
# ---------------------------------------------------------------------------

class TestCheckModelMismatch:
    def test_opus_on_docs_is_mismatch(self):
        assert check_model_mismatch(_OPUS, "documentation") is True

    def test_haiku_on_docs_is_no_mismatch(self):
        assert check_model_mismatch(_HAIKU, "documentation") is False

    def test_sonnet_on_docs_is_mismatch(self):
        assert check_model_mismatch(_SONNET, "documentation") is True

    def test_opus_on_implementation_is_mismatch(self):
        assert check_model_mismatch(_OPUS, "implementation") is True

    def test_sonnet_on_implementation_is_no_mismatch(self):
        assert check_model_mismatch(_SONNET, "implementation") is False

    def test_unknown_task_type_no_mismatch(self):
        assert check_model_mismatch(_OPUS, "unknown") is False

    def test_unknown_model_no_mismatch(self):
        assert check_model_mismatch("claude-unknown-99", "documentation") is False


# ---------------------------------------------------------------------------
# Unit: get_run_model_recommendations
# ---------------------------------------------------------------------------

class TestGetRunModelRecommendations:

    def test_docs_pr_on_opus_is_flagged_mismatch(self):
        """A docs PR (docs/readme) using Opus must be flagged as mismatch."""
        conn = _make_conn()
        _insert_run(conn, "run-1")
        _insert_pr_run(conn, "run-1", 0, "sess-docs", "docs/readme")
        _insert_event(conn, "ev-1", "sess-docs", _OPUS)
        _insert_prompt(conn, "pr-1", "sess-docs")
        conn.commit()

        result = get_run_model_recommendations(conn, "run-1")
        pr0 = result["per_pr"][0]
        assert pr0["has_mismatch"] is True
        assert pr0["task_type"] == "documentation"
        assert pr0["recommended_model"] == _HAIKU
        assert pr0["actual_model"] == _OPUS

    def test_docs_pr_on_opus_has_positive_savings(self):
        """Docs PR using Opus must produce a positive savings estimate."""
        conn = _make_conn()
        _insert_run(conn, "run-2")
        _insert_pr_run(conn, "run-2", 0, "sess-s2", "docs/readme")
        _insert_event(conn, "ev-s2", "sess-s2", _OPUS,
                      input_tokens=100_000, output_tokens=20_000)
        _insert_prompt(conn, "pr-s2", "sess-s2",
                       input_tokens=100_000, output_tokens=20_000)
        conn.commit()

        result = get_run_model_recommendations(conn, "run-2")
        pr0 = result["per_pr"][0]
        savings = pr0["potential_savings_usd"]
        assert savings > 0.0, f"Expected positive savings, got {savings}"

    def test_savings_math_is_correct(self):
        """
        100K input + 20K output:
        Opus  = (100k*5 + 20k*25) / 1M = (500k + 500k) / 1M = $1.00
        Haiku = (100k*1 + 20k*5)  / 1M = (100k + 100k) / 1M = $0.20
        Savings = $0.80
        """
        conn = _make_conn()
        _insert_run(conn, "run-math")
        _insert_pr_run(conn, "run-math", 0, "sess-math", "docs/x")
        _insert_event(conn, "ev-math", "sess-math", _OPUS,
                      input_tokens=100_000, output_tokens=20_000)
        _insert_prompt(conn, "pr-math", "sess-math",
                       input_tokens=100_000, output_tokens=20_000)
        conn.commit()

        result = get_run_model_recommendations(conn, "run-math")
        savings = result["per_pr"][0]["potential_savings_usd"]
        assert abs(savings - 0.80) < 0.001, f"Expected ~$0.80, got ${savings}"

    def test_run_level_savings_sum(self):
        """Run-level potential_savings_usd sums across all mismatched PRs."""
        conn = _make_conn()
        _insert_run(conn, "run-sum")
        _insert_pr_run(conn, "run-sum", 0, "sess-a", "docs/a")
        _insert_pr_run(conn, "run-sum", 1, "sess-b", "docs/b")
        for sid, eid, pid in [("sess-a", "ev-a", "pr-a"), ("sess-b", "ev-b", "pr-b")]:
            _insert_event(conn, eid, sid, _OPUS,
                          input_tokens=100_000, output_tokens=20_000)
            _insert_prompt(conn, pid, sid,
                           input_tokens=100_000, output_tokens=20_000)
        conn.commit()

        result = get_run_model_recommendations(conn, "run-sum")
        assert abs(result["potential_savings_usd"] - 1.60) < 0.001

    def test_no_mismatch_no_savings(self):
        """An implementation PR using Sonnet (the recommended model) yields no savings."""
        conn = _make_conn()
        _insert_run(conn, "run-ok")
        _insert_pr_run(conn, "run-ok", 0, "sess-ok", "feat/new-thing")
        _insert_event(conn, "ev-ok", "sess-ok", _SONNET,
                      input_tokens=100_000, output_tokens=20_000)
        _insert_prompt(conn, "pr-ok", "sess-ok",
                       input_tokens=100_000, output_tokens=20_000)
        conn.commit()

        result = get_run_model_recommendations(conn, "run-ok")
        assert result["per_pr"][0]["has_mismatch"] is False
        assert result["per_pr"][0]["potential_savings_usd"] == 0.0
        assert result["potential_savings_usd"] == 0.0

    def test_empty_run_returns_zero_savings(self):
        conn = _make_conn()
        _insert_run(conn, "run-empty")
        conn.commit()
        result = get_run_model_recommendations(conn, "run-empty")
        assert result["per_pr"] == []
        assert result["potential_savings_usd"] == 0.0

    def test_advisory_note_present(self):
        conn = _make_conn()
        _insert_run(conn, "run-note")
        conn.commit()
        result = get_run_model_recommendations(conn, "run-note")
        assert "advisory_note" in result
        assert len(result["advisory_note"]) > 0

    def test_no_session_yields_unknown_actual_model(self):
        """A pr_run with no session_id should have actual_model=None, mismatch=False."""
        conn = _make_conn()
        _insert_run(conn, "run-no-sess")
        conn.execute(
            """INSERT INTO pr_runs (run_id, pr_number, session_id, branch, flag_status, status)
               VALUES ('run-no-sess', 0, NULL, 'docs/x', 'GREEN', 'success')"""
        )
        conn.commit()
        result = get_run_model_recommendations(conn, "run-no-sess")
        pr0 = result["per_pr"][0]
        assert pr0["actual_model"] is None
        assert pr0["has_mismatch"] is False

    def test_multiple_prs_mixed_mismatch(self):
        """A run with one docs/Opus PR and one feat/Sonnet PR: only docs is flagged."""
        conn = _make_conn()
        _insert_run(conn, "run-mix")
        _insert_pr_run(conn, "run-mix", 0, "sess-docs-mix", "docs/x")
        _insert_pr_run(conn, "run-mix", 1, "sess-feat-mix", "feat/y")
        _insert_event(conn, "ev-docs", "sess-docs-mix", _OPUS,
                      input_tokens=100_000, output_tokens=20_000)
        _insert_event(conn, "ev-feat", "sess-feat-mix", _SONNET,
                      input_tokens=100_000, output_tokens=20_000)
        _insert_prompt(conn, "pr-docs", "sess-docs-mix",
                       input_tokens=100_000, output_tokens=20_000)
        _insert_prompt(conn, "pr-feat", "sess-feat-mix",
                       input_tokens=100_000, output_tokens=20_000)
        conn.commit()

        result = get_run_model_recommendations(conn, "run-mix")
        by_pr = {p["pr_number"]: p for p in result["per_pr"]}
        assert by_pr[0]["has_mismatch"] is True
        assert by_pr[1]["has_mismatch"] is False
        assert result["potential_savings_usd"] > 0.0


# ---------------------------------------------------------------------------
# Integration: TestClient
# ---------------------------------------------------------------------------

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_model_rec_run.db"
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    init_db()
    yield db_path


@pytest.fixture()
def client(tmp_db):
    from backend.api import app

    @asynccontextmanager
    async def noop_lifespan(a):
        yield

    app.router.lifespan_context = noop_lifespan
    return TestClient(app, raise_server_exceptions=True)


def _seed_model_rec_run(tmp_db, run_id: str = "run-api") -> str:
    """
    Seed one run with two pr_runs:
      PR0: docs/readme branch, session using Opus (mismatch)
      PR1: feat/new branch, session using Sonnet (no mismatch)
    """
    conn = sqlite3.connect(str(tmp_db))
    conn.row_factory = sqlite3.Row

    conn.execute(
        "INSERT OR IGNORE INTO runs (run_id, repo, status, source) VALUES (?, 'testrepo', 'complete', 'test')",
        (run_id,),
    )
    conn.execute(
        """INSERT OR IGNORE INTO pr_runs
               (run_id, pr_number, session_id, branch, flag_status, status)
           VALUES (?, 0, 'sess-docs', 'docs/readme', 'GREEN', 'success')""",
        (run_id,),
    )
    conn.execute(
        """INSERT OR IGNORE INTO pr_runs
               (run_id, pr_number, session_id, branch, flag_status, status)
           VALUES (?, 1, 'sess-feat', 'feat/new', 'GREEN', 'success')""",
        (run_id,),
    )
    # Events: Opus for docs session, Sonnet for feat session
    conn.execute(
        """INSERT OR IGNORE INTO events
               (uuid, session_id, file_path, event_type, timestamp, model, input_tokens, output_tokens)
           VALUES ('ev-d', 'sess-docs', '', 'assistant', '2026-01-01T00:00:00', ?, 100000, 20000)""",
        (_OPUS,),
    )
    conn.execute(
        """INSERT OR IGNORE INTO events
               (uuid, session_id, file_path, event_type, timestamp, model, input_tokens, output_tokens)
           VALUES ('ev-f', 'sess-feat', '', 'assistant', '2026-01-01T00:00:00', ?, 100000, 20000)""",
        (_SONNET,),
    )
    # Prompts for token breakdown
    conn.execute(
        """INSERT OR IGNORE INTO prompts
               (prompt_uuid, session_id, timestamp, total_input_tokens, total_output_tokens)
           VALUES ('p-d', 'sess-docs', '2026-01-01T00:00:00', 100000, 20000)""",
    )
    conn.execute(
        """INSERT OR IGNORE INTO prompts
               (prompt_uuid, session_id, timestamp, total_input_tokens, total_output_tokens)
           VALUES ('p-f', 'sess-feat', '2026-01-01T00:00:00', 100000, 20000)""",
    )
    conn.commit()
    conn.close()
    return run_id


class TestRunModelRecsAPI:
    def test_endpoint_200(self, tmp_db, client):
        run_id = _seed_model_rec_run(tmp_db)
        r = client.get(f"/runs/{run_id}/model-recommendations")
        assert r.status_code == 200

    def test_404_for_unknown_run(self, tmp_db, client):
        r = client.get("/runs/no-such-run/model-recommendations")
        assert r.status_code == 404

    def test_per_pr_list_present(self, tmp_db, client):
        run_id = _seed_model_rec_run(tmp_db)
        body = client.get(f"/runs/{run_id}/model-recommendations").json()
        assert "per_pr" in body
        assert len(body["per_pr"]) == 2

    def test_per_pr_has_required_fields(self, tmp_db, client):
        run_id = _seed_model_rec_run(tmp_db)
        body = client.get(f"/runs/{run_id}/model-recommendations").json()
        for pr in body["per_pr"]:
            assert "task_type" in pr
            assert "recommended_model" in pr
            assert "actual_model" in pr
            assert "has_mismatch" in pr
            assert "potential_savings_usd" in pr

    def test_docs_pr_is_flagged_mismatch(self, tmp_db, client):
        run_id = _seed_model_rec_run(tmp_db)
        body = client.get(f"/runs/{run_id}/model-recommendations").json()
        docs_pr = next(p for p in body["per_pr"] if p["pr_number"] == 0)
        assert docs_pr["has_mismatch"] is True
        assert docs_pr["task_type"] == "documentation"
        assert docs_pr["recommended_model"] == _HAIKU
        assert docs_pr["actual_model"] == _OPUS

    def test_feat_pr_is_not_mismatch(self, tmp_db, client):
        run_id = _seed_model_rec_run(tmp_db)
        body = client.get(f"/runs/{run_id}/model-recommendations").json()
        feat_pr = next(p for p in body["per_pr"] if p["pr_number"] == 1)
        assert feat_pr["has_mismatch"] is False

    def test_run_level_savings_positive(self, tmp_db, client):
        run_id = _seed_model_rec_run(tmp_db)
        body = client.get(f"/runs/{run_id}/model-recommendations").json()
        assert body["potential_savings_usd"] > 0.0

    def test_advisory_note_present(self, tmp_db, client):
        run_id = _seed_model_rec_run(tmp_db)
        body = client.get(f"/runs/{run_id}/model-recommendations").json()
        assert "advisory_note" in body
        assert len(body["advisory_note"]) > 0

    def test_run_id_in_response(self, tmp_db, client):
        run_id = _seed_model_rec_run(tmp_db)
        body = client.get(f"/runs/{run_id}/model-recommendations").json()
        assert body["run_id"] == run_id

    def test_by_task_with_run_id_filters_to_run(self, tmp_db, client):
        run_id = _seed_model_rec_run(tmp_db)
        r = client.get("/model-recommendations/by-task", params={"run_id": run_id})
        assert r.status_code == 200
        body = r.json()
        assert "by_task" in body
        assert body["run_id"] == run_id

    def test_by_task_without_run_id_still_works(self, tmp_db, client):
        r = client.get("/model-recommendations/by-task")
        assert r.status_code == 200
        assert "by_task" in r.json()
