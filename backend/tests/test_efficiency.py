"""
FR-008: Per-PR efficiency scoring tests.

Acceptance:
- A cheap, clean, GREEN, 0-loop PR outscores an expensive, RED, high-loop PR.
- Scores are bounded to [1, 10].
- Monotonic ordering on a synthetic 5-PR gradient.
- GET /runs/{run_id}/efficiency returns ranked PRs each with a numeric score
  and a rationale string; top-3 expensive/inefficient flags are present.
"""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

import backend.db as db_module
from backend.db import init_db
from backend.efficiency import compute_run_efficiency, populate_efficiency_for_run


# ---------------------------------------------------------------------------
# Minimal in-memory schema
# ---------------------------------------------------------------------------

_SCHEMA = """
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

CREATE TABLE IF NOT EXISTS runs (
    run_id               TEXT PRIMARY KEY,
    repo                 TEXT,
    branch               TEXT,
    start_time           TEXT,
    end_time             TEXT,
    pr_count             INTEGER,
    total_notional_cost  REAL,
    status               TEXT,
    source               TEXT
);
"""


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    conn.commit()
    return conn


def _insert_pr_run(
    conn,
    run_id: str,
    pr_number: int,
    *,
    flag_status: str = "GREEN",
    status: str = "success",
    notional_cost: float = 0.05,
    total_tokens: int = 10000,
    runtime_minutes: float = 5.0,
    loop_count: int = 0,
    review_score: int | None = None,
    session_id: str | None = None,
):
    conn.execute(
        """
        INSERT INTO pr_runs
            (run_id, pr_number, session_id, flag_status, status,
             notional_cost, total_tokens, runtime_minutes, loop_count, review_score)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (run_id, pr_number, session_id, flag_status, status,
         notional_cost, total_tokens, runtime_minutes, loop_count, review_score),
    )


def _insert_run(conn, run_id: str, repo: str = "repo"):
    conn.execute(
        "INSERT INTO runs (run_id, repo, status, source) VALUES (?, ?, 'complete', 'test')",
        (run_id, repo),
    )


def _insert_prompt(
    conn,
    session_id: str,
    prompt_uuid: str,
    *,
    cache_read: int = 0,
    input_tok: int = 10000,
):
    conn.execute(
        """
        INSERT INTO prompts
            (prompt_uuid, session_id, timestamp, total_input_tokens, total_cache_read_tokens)
        VALUES (?, ?, '2026-01-01T00:00:00', ?, ?)
        """,
        (prompt_uuid, session_id, input_tok, cache_read),
    )


# ---------------------------------------------------------------------------
# Unit: compute_run_efficiency
# ---------------------------------------------------------------------------

class TestComputeRunEfficiency:
    def test_cheap_green_outscores_expensive_red(self):
        """A cheap GREEN 0-loop PR must outscore an expensive RED high-loop PR."""
        conn = _make_conn()
        _insert_pr_run(
            conn, "run-1", 0,
            flag_status="GREEN", status="success",
            notional_cost=0.01, total_tokens=5_000,
            runtime_minutes=2.0, loop_count=0,
        )
        _insert_pr_run(
            conn, "run-1", 1,
            flag_status="RED", status="redflag",
            notional_cost=0.50, total_tokens=80_000,
            runtime_minutes=20.0, loop_count=3,
        )
        conn.commit()

        ranked = compute_run_efficiency(conn, "run-1")
        assert len(ranked) == 2

        score_by_pr = {r["pr_number"]: r["efficiency_score"] for r in ranked}
        assert score_by_pr[0] > score_by_pr[1], (
            f"Cheap GREEN PR0 ({score_by_pr[0]}) should outscore expensive RED PR1 ({score_by_pr[1]})"
        )

    def test_scores_bounded_1_to_10(self):
        conn = _make_conn()
        for i in range(5):
            _insert_pr_run(conn, "run-2", i, notional_cost=0.01 * (i + 1))
        conn.commit()

        ranked = compute_run_efficiency(conn, "run-2")
        for r in ranked:
            assert 1.0 <= r["efficiency_score"] <= 10.0, (
                f"Score {r['efficiency_score']} out of [1, 10] for PR{r['pr_number']}"
            )

    def test_monotonic_ordering_on_gradient(self):
        """5-PR gradient: cheapest/greenest should rank first, most expensive/red last."""
        conn = _make_conn()
        _insert_pr_run(conn, "run-3", 0, notional_cost=0.01, loop_count=0, flag_status="GREEN", total_tokens=5_000,  runtime_minutes=2.0)
        _insert_pr_run(conn, "run-3", 1, notional_cost=0.05, loop_count=0, flag_status="GREEN", total_tokens=15_000, runtime_minutes=5.0)
        _insert_pr_run(conn, "run-3", 2, notional_cost=0.10, loop_count=1, flag_status="GREEN", total_tokens=30_000, runtime_minutes=8.0)
        _insert_pr_run(conn, "run-3", 3, notional_cost=0.20, loop_count=2, flag_status="YELLOW", total_tokens=50_000, runtime_minutes=12.0)
        _insert_pr_run(conn, "run-3", 4, notional_cost=0.50, loop_count=3, flag_status="RED",    total_tokens=80_000, runtime_minutes=20.0)
        conn.commit()

        ranked = compute_run_efficiency(conn, "run-3")
        scores = [r["efficiency_score"] for r in ranked]

        # Ranked list should be descending (best-first)
        assert scores == sorted(scores, reverse=True), (
            f"Scores not descending: {scores}"
        )
        # First PR (by pr_number 0) should have the highest score
        first_pr_score = next(r["efficiency_score"] for r in ranked if r["pr_number"] == 0)
        last_pr_score  = next(r["efficiency_score"] for r in ranked if r["pr_number"] == 4)
        assert first_pr_score > last_pr_score

    def test_single_pr_returns_midpoint(self):
        """A run with one PR should default to 5.0 (no peer comparison)."""
        conn = _make_conn()
        _insert_pr_run(conn, "run-s", 0)
        conn.commit()

        ranked = compute_run_efficiency(conn, "run-s")
        assert len(ranked) == 1
        assert ranked[0]["efficiency_score"] == 5.0

    def test_empty_run_returns_empty_list(self):
        conn = _make_conn()
        result = compute_run_efficiency(conn, "nonexistent-run")
        assert result == []

    def test_rationale_is_non_empty_string(self):
        conn = _make_conn()
        _insert_pr_run(conn, "run-4", 0, notional_cost=0.01, flag_status="GREEN")
        _insert_pr_run(conn, "run-4", 1, notional_cost=0.50, flag_status="RED")
        conn.commit()

        ranked = compute_run_efficiency(conn, "run-4")
        for r in ranked:
            assert isinstance(r["rationale"], str)
            assert len(r["rationale"]) > 0

    def test_is_expensive_flags_top_3(self):
        """Top-3 by cost are flagged is_expensive=True."""
        conn = _make_conn()
        costs = [0.01, 0.50, 0.30, 0.20, 0.10]
        for i, c in enumerate(costs):
            _insert_pr_run(conn, "run-5", i, notional_cost=c)
        conn.commit()

        ranked = compute_run_efficiency(conn, "run-5")
        expensive_prs = {r["pr_number"] for r in ranked if r["is_expensive"]}
        # Top-3 costs: 0.50 (pr1), 0.30 (pr2), 0.20 (pr3)
        assert expensive_prs == {1, 2, 3}

    def test_is_inefficient_flags_bottom_3_when_enough_peers(self):
        """Bottom-3 efficiency scores flagged only when run has >3 PRs."""
        conn = _make_conn()
        costs = [0.01, 0.50, 0.30, 0.20, 0.10]
        for i, c in enumerate(costs):
            _insert_pr_run(conn, "run-6", i, notional_cost=c)
        conn.commit()

        ranked = compute_run_efficiency(conn, "run-6")
        inefficient_prs = [r for r in ranked if r["is_inefficient"]]
        assert len(inefficient_prs) == 3

    def test_no_inefficient_flag_for_3_or_fewer_prs(self):
        """With ≤3 PRs, is_inefficient should never be set (ambiguous)."""
        conn = _make_conn()
        for i in range(3):
            _insert_pr_run(conn, "run-7", i, notional_cost=0.1 * (i + 1))
        conn.commit()

        ranked = compute_run_efficiency(conn, "run-7")
        assert all(not r["is_inefficient"] for r in ranked)

    def test_cache_hit_ratio_enriched(self):
        """cache_hit_ratio is computed from the prompts table for a session."""
        conn = _make_conn()
        _insert_pr_run(conn, "run-8", 0, session_id="sess-A", notional_cost=0.01)
        _insert_pr_run(conn, "run-8", 1, session_id="sess-B", notional_cost=0.02)
        # sess-A: 50% cache hit ratio
        _insert_prompt(conn, "sess-A", "p-a1", cache_read=5_000, input_tok=5_000)
        # sess-B: 0% cache hit ratio
        _insert_prompt(conn, "sess-B", "p-b1", cache_read=0,     input_tok=10_000)
        conn.commit()

        ranked = compute_run_efficiency(conn, "run-8")
        by_pr = {r["pr_number"]: r for r in ranked}
        assert by_pr[0]["cache_hit_ratio"] == pytest.approx(0.5, abs=1e-4)
        assert by_pr[1]["cache_hit_ratio"] == pytest.approx(0.0, abs=1e-4)

    def test_results_sorted_best_first(self):
        conn = _make_conn()
        _insert_pr_run(conn, "run-9", 0, notional_cost=0.01, flag_status="GREEN")
        _insert_pr_run(conn, "run-9", 1, notional_cost=0.50, flag_status="RED", loop_count=3)
        conn.commit()

        ranked = compute_run_efficiency(conn, "run-9")
        assert ranked[0]["efficiency_score"] >= ranked[-1]["efficiency_score"]


# ---------------------------------------------------------------------------
# Unit: populate_efficiency_for_run
# ---------------------------------------------------------------------------

class TestPopulateEfficiency:
    def test_writes_score_to_pr_runs(self):
        conn = _make_conn()
        _insert_pr_run(conn, "run-p", 0, notional_cost=0.01, flag_status="GREEN")
        _insert_pr_run(conn, "run-p", 1, notional_cost=0.50, flag_status="RED")
        conn.commit()

        updated = populate_efficiency_for_run(conn, "run-p")
        assert updated == 2

        rows = conn.execute(
            "SELECT pr_number, efficiency_score FROM pr_runs WHERE run_id='run-p'"
        ).fetchall()
        for row in rows:
            assert row["efficiency_score"] is not None
            assert 1.0 <= row["efficiency_score"] <= 10.0

    def test_returns_count_of_updated_rows(self):
        conn = _make_conn()
        for i in range(4):
            _insert_pr_run(conn, "run-q", i, notional_cost=0.1 * (i + 1))
        conn.commit()

        count = populate_efficiency_for_run(conn, "run-q")
        assert count == 4


# ---------------------------------------------------------------------------
# Integration: TestClient
# ---------------------------------------------------------------------------

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_eff.db"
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


def _seed_efficiency_run(tmp_db, run_id: str = "run-api-test") -> str:
    """Insert a run + 5 pr_runs with a clear cost/flag gradient."""
    import sqlite3 as _sqlite3
    conn = _sqlite3.connect(str(tmp_db))
    conn.row_factory = _sqlite3.Row

    conn.execute(
        "INSERT INTO runs (run_id, repo, status, source) VALUES (?, 'testrepo', 'complete', 'test')",
        (run_id,),
    )
    params = [
        (run_id, 0, "GREEN",  "success", 0.01, 5_000,  2.0, 0),
        (run_id, 1, "GREEN",  "success", 0.05, 10_000, 4.0, 0),
        (run_id, 2, "GREEN",  "success", 0.10, 20_000, 7.0, 1),
        (run_id, 3, "YELLOW", "done",    0.20, 40_000, 12.0, 2),
        (run_id, 4, "RED",    "redflag", 0.50, 80_000, 20.0, 3),
    ]
    for run_id_, pr_num, flag, status, cost, tokens, runtime, loops in params:
        conn.execute(
            """
            INSERT INTO pr_runs
                (run_id, pr_number, flag_status, status, notional_cost, total_tokens, runtime_minutes, loop_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (run_id_, pr_num, flag, status, cost, tokens, runtime, loops),
        )
    conn.commit()
    conn.close()
    return run_id


class TestEfficiencyAPI:
    def test_efficiency_endpoint_200(self, tmp_db, client):
        run_id = _seed_efficiency_run(tmp_db)
        r = client.get(f"/runs/{run_id}/efficiency")
        assert r.status_code == 200

    def test_efficiency_returns_ranked_list(self, tmp_db, client):
        run_id = _seed_efficiency_run(tmp_db)
        body = client.get(f"/runs/{run_id}/efficiency").json()
        assert "ranked" in body
        assert len(body["ranked"]) == 5

    def test_each_ranked_pr_has_score_and_rationale(self, tmp_db, client):
        run_id = _seed_efficiency_run(tmp_db)
        body = client.get(f"/runs/{run_id}/efficiency").json()
        for pr in body["ranked"]:
            assert isinstance(pr["efficiency_score"], (int, float)), (
                f"efficiency_score not numeric: {pr['efficiency_score']}"
            )
            assert isinstance(pr["rationale"], str)
            assert len(pr["rationale"]) > 0

    def test_scores_in_range(self, tmp_db, client):
        run_id = _seed_efficiency_run(tmp_db)
        body = client.get(f"/runs/{run_id}/efficiency").json()
        for pr in body["ranked"]:
            assert 1.0 <= pr["efficiency_score"] <= 10.0

    def test_ranked_list_is_descending(self, tmp_db, client):
        run_id = _seed_efficiency_run(tmp_db)
        body = client.get(f"/runs/{run_id}/efficiency").json()
        scores = [pr["efficiency_score"] for pr in body["ranked"]]
        assert scores == sorted(scores, reverse=True)

    def test_outliers_present(self, tmp_db, client):
        run_id = _seed_efficiency_run(tmp_db)
        body = client.get(f"/runs/{run_id}/efficiency").json()
        assert "outliers" in body
        assert "top_expensive" in body["outliers"]
        assert "least_efficient" in body["outliers"]

    def test_top_3_expensive_flagged(self, tmp_db, client):
        run_id = _seed_efficiency_run(tmp_db)
        body = client.get(f"/runs/{run_id}/efficiency").json()
        expensive_pr_numbers = {pr["pr_number"] for pr in body["ranked"] if pr["is_expensive"]}
        # Costs: PR4=$0.50, PR3=$0.20, PR2=$0.10 → top-3
        assert expensive_pr_numbers == {2, 3, 4}

    def test_least_efficient_flagged(self, tmp_db, client):
        run_id = _seed_efficiency_run(tmp_db)
        body = client.get(f"/runs/{run_id}/efficiency").json()
        least_eff = [pr["pr_number"] for pr in body["ranked"] if pr["is_inefficient"]]
        assert len(least_eff) == 3

    def test_efficiency_404_for_unknown_run(self, tmp_db, client):
        r = client.get("/runs/no-such-run/efficiency")
        assert r.status_code == 404

    def test_get_run_includes_efficiency_fields(self, tmp_db, client):
        run_id = _seed_efficiency_run(tmp_db)
        body = client.get(f"/runs/{run_id}").json()
        for pr in body["pr_runs"]:
            assert "is_expensive" in pr
            assert "is_inefficient" in pr

    def test_cheap_green_pr_ranks_above_expensive_red(self, tmp_db, client):
        run_id = _seed_efficiency_run(tmp_db)
        body = client.get(f"/runs/{run_id}/efficiency").json()
        by_pr = {pr["pr_number"]: pr["efficiency_score"] for pr in body["ranked"]}
        # PR0 (cheap, GREEN) must outscore PR4 (expensive, RED)
        assert by_pr[0] > by_pr[4], (
            f"PR0 score={by_pr[0]} should exceed PR4 score={by_pr[4]}"
        )
