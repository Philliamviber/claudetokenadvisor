"""
PR2 — FR-002: Run grouping tests.

Acceptance:
  - 20-PR synthetic orchestrator fixture → one run + 20 pr_runs
  - GET /runs returns the synthetic run
  - GET /runs/{run_id} returns child rows each carrying notional_cost,
    total_tokens, runtime_minutes, pr_number
  - Inferred-path test: source='inferred', flag_status='unknown'
"""
from __future__ import annotations

import sqlite3
import tempfile
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.db as db_module
from backend.db import init_db, upsert_session
from backend.runs import reconstruct_runs, _build_inferred_runs, _repo_from_cwd


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_runs.db"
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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_session(
    session_id: str,
    cwd: str,
    branch: str,
    start_offset_h: float,
    duration_m: float = 10.0,
    cost: float = 0.01,
    tokens: int = 1000,
) -> dict:
    base = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    start = base + timedelta(hours=start_offset_h)
    end   = start + timedelta(minutes=duration_m)
    return {
        "session_id":   session_id,
        "file_path":    f"/tmp/{session_id}.jsonl",
        "cwd":          cwd,
        "git_branch":   branch,
        "start_time":   start.isoformat(),
        "end_time":     end.isoformat(),
        "event_count":  5,
        "total_input_tokens":           tokens // 2,
        "total_output_tokens":          tokens // 2,
        "total_cache_read_tokens":      0,
        "total_cache_write_5m_tokens":  0,
        "total_cache_write_1h_tokens":  0,
        "notional_cost": cost,
        "is_lifecycle":  0,
    }


def _seed_20_sessions(tmp_db: Path, repo: str = "myrepo", branch: str = "advisor-v2"):
    """Insert 20 sessions spaced 15 minutes apart (all within one run window)."""
    conn = sqlite3.connect(str(tmp_db))
    conn.row_factory = sqlite3.Row
    for i in range(20):
        sess = _make_session(
            session_id=f"sess-{i:02d}",
            cwd=f"/home/user/{repo}",
            branch=branch,
            start_offset_h=i * 0.25,   # 15-minute spacing — within 30-min gap threshold
            cost=round(0.01 * (i + 1), 4),
            tokens=500 * (i + 1),
        )
        upsert_session(conn, sess)
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Unit tests: inferred-path logic
# ---------------------------------------------------------------------------

class TestInferredPath:
    def test_single_repo_branch_produces_one_run(self):
        sessions = [
            _make_session(f"s{i}", "/proj/repo", "main", i * 0.25)
            for i in range(5)
        ]
        results = _build_inferred_runs(sessions)
        assert len(results) == 1
        run = results[0]["run"]
        assert run["source"] == "inferred"
        assert run["pr_count"] == 5
        assert len(results[0]["pr_runs"]) == 5

    def test_pr_runs_have_unknown_flag_status(self):
        sessions = [_make_session("sx", "/proj/repo", "main", 0.0)]
        results = _build_inferred_runs(sessions)
        assert results[0]["pr_runs"][0]["flag_status"] == "unknown"

    def test_gap_splits_into_two_runs(self):
        early = [_make_session(f"e{i}", "/p/r", "main", i * 0.25) for i in range(3)]
        # 2-hour gap: sessions starting at hours 3, 4
        late  = [_make_session(f"l{i}", "/p/r", "main", 3.0 + i * 0.25) for i in range(2)]
        results = _build_inferred_runs(early + late)
        assert len(results) == 2

    def test_different_branch_separate_runs(self):
        a = [_make_session("a0", "/p/r", "feature", 0.0)]
        b = [_make_session("b0", "/p/r", "main",    0.1)]
        results = _build_inferred_runs(a + b)
        assert len(results) == 2

    def test_pr_number_assigned_in_order(self):
        sessions = [_make_session(f"o{i}", "/p/r", "main", i * 0.2) for i in range(4)]
        results = _build_inferred_runs(sessions)
        pr_nums = [pr["pr_number"] for pr in results[0]["pr_runs"]]
        assert pr_nums == list(range(4))

    def test_rollup_cost_and_tokens(self):
        sessions = [
            _make_session("c0", "/p/r", "main", 0.0, cost=0.10, tokens=100),
            _make_session("c1", "/p/r", "main", 0.2, cost=0.20, tokens=200),
        ]
        results = _build_inferred_runs(sessions)
        run = results[0]["run"]
        assert abs(run["total_notional_cost"] - 0.30) < 1e-5
        pr_tokens = sum(pr["total_tokens"] for pr in results[0]["pr_runs"])
        assert pr_tokens == 300


# ---------------------------------------------------------------------------
# Integration: 20-PR fixture through reconstruct_runs + API
# ---------------------------------------------------------------------------

class TestReconstructRuns:
    def test_20pr_fixture_one_run_20_children(self, tmp_db, monkeypatch):
        _seed_20_sessions(tmp_db)
        count = reconstruct_runs()
        assert count >= 1

        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row

        runs = conn.execute("SELECT * FROM runs WHERE source = 'inferred'").fetchall()
        # All 20 sessions share same repo+branch+tight spacing → exactly one run
        assert len(runs) == 1, f"Expected 1 run, got {len(runs)}"

        run_id = runs[0]["run_id"]
        pr_rows = conn.execute(
            "SELECT * FROM pr_runs WHERE run_id = ?", (run_id,)
        ).fetchall()
        assert len(pr_rows) == 20, f"Expected 20 pr_runs, got {len(pr_rows)}"
        conn.close()

    def test_pr_runs_carry_required_fields(self, tmp_db):
        _seed_20_sessions(tmp_db)
        reconstruct_runs()

        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        pr_rows = conn.execute(
            "SELECT pr.* FROM pr_runs pr JOIN runs r ON r.run_id = pr.run_id WHERE r.source = 'inferred'"
        ).fetchall()
        for pr in pr_rows:
            d = dict(pr)
            assert d["pr_number"] is not None
            assert d["notional_cost"] is not None
            assert d["total_tokens"] is not None
            assert d["runtime_minutes"] is not None
        conn.close()

    def test_upsert_idempotent(self, tmp_db):
        _seed_20_sessions(tmp_db)
        reconstruct_runs()
        reconstruct_runs()  # second call must be a no-op

        conn = sqlite3.connect(str(tmp_db))
        run_count = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        pr_count  = conn.execute("SELECT COUNT(*) FROM pr_runs").fetchone()[0]
        conn.close()
        assert run_count == 1
        assert pr_count == 20


# ---------------------------------------------------------------------------
# API tests via TestClient
# ---------------------------------------------------------------------------

class TestRunsAPI:
    def _seed_and_reconstruct(self, tmp_db):
        _seed_20_sessions(tmp_db)
        reconstruct_runs()

    def test_get_runs_returns_list(self, tmp_db, client):
        self._seed_and_reconstruct(tmp_db)
        r = client.get("/runs")
        assert r.status_code == 200
        body = r.json()
        assert "runs" in body
        assert len(body["runs"]) >= 1

    def test_get_runs_includes_synthetic_run(self, tmp_db, client):
        self._seed_and_reconstruct(tmp_db)
        r = client.get("/runs")
        sources = [run["source"] for run in r.json()["runs"]]
        assert "inferred" in sources

    def test_get_run_detail_200(self, tmp_db, client):
        self._seed_and_reconstruct(tmp_db)
        runs = client.get("/runs").json()["runs"]
        run_id = runs[0]["run_id"]
        r = client.get(f"/runs/{run_id}")
        assert r.status_code == 200
        body = r.json()
        assert "run" in body
        assert "pr_runs" in body

    def test_get_run_detail_pr_runs_count(self, tmp_db, client):
        self._seed_and_reconstruct(tmp_db)
        # Find the inferred run with 20 children
        runs = client.get("/runs").json()["runs"]
        inferred = [r for r in runs if r["source"] == "inferred"][0]
        detail = client.get(f"/runs/{inferred['run_id']}").json()
        assert len(detail["pr_runs"]) == 20

    def test_get_run_detail_child_fields(self, tmp_db, client):
        self._seed_and_reconstruct(tmp_db)
        runs = client.get("/runs").json()["runs"]
        run_id = runs[0]["run_id"]
        detail = client.get(f"/runs/{run_id}").json()
        for pr in detail["pr_runs"]:
            assert "pr_number" in pr
            assert "notional_cost" in pr
            assert "total_tokens" in pr
            assert "runtime_minutes" in pr

    def test_get_run_404(self, tmp_db, client):
        r = client.get("/runs/nonexistent-run-id")
        assert r.status_code == 404

    def test_runs_newest_first(self, tmp_db, client):
        self._seed_and_reconstruct(tmp_db)
        runs = client.get("/runs").json()["runs"]
        if len(runs) >= 2:
            starts = [r["start_time"] for r in runs if r.get("start_time")]
            assert starts == sorted(starts, reverse=True)


# ---------------------------------------------------------------------------
# Orchestrator path: synthetic .orchestrator/ directory
# ---------------------------------------------------------------------------

class TestOrchestratorPath:
    def _make_orch_dir(self, tmp_path: Path, pr_count: int) -> Path:
        orch = tmp_path / "myrepo" / ".orchestrator"
        (orch / "prompts").mkdir(parents=True)
        (orch / "flags").mkdir(parents=True)
        for i in range(pr_count):
            (orch / "prompts" / f"pr{i}.md").write_text(f"# PR {i} prompt\n")
            (orch / "flags" / f"greenflagpr{i}.md").write_text("STATUS: GREEN\n")
        return orch

    def test_orchestrator_source_set(self, tmp_db, tmp_path):
        orch_dir = self._make_orch_dir(tmp_path, 3)
        # Seed matching sessions
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        for i in range(3):
            sess = _make_session(
                f"orch-sess-{i}",
                cwd=str(tmp_path / "myrepo"),
                branch="main",
                start_offset_h=i * 0.25,
            )
            upsert_session(conn, sess)
        conn.commit()
        conn.close()

        reconstruct_runs(orchestrator_dir=orch_dir)

        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        run = conn.execute("SELECT * FROM runs WHERE source = 'orchestrator'").fetchone()
        assert run is not None
        pr_rows = conn.execute(
            "SELECT * FROM pr_runs WHERE run_id = ?", (run["run_id"],)
        ).fetchall()
        assert len(pr_rows) == 3
        conn.close()

    def test_no_orchestrator_dir_does_not_crash(self, tmp_db):
        _seed_20_sessions(tmp_db)
        count = reconstruct_runs(orchestrator_dir=None)
        assert count >= 1

    def test_absent_orchestrator_dir_uses_inferred(self, tmp_db, tmp_path):
        _seed_20_sessions(tmp_db)
        nonexistent = tmp_path / "no_such_dir" / ".orchestrator"
        count = reconstruct_runs(orchestrator_dir=nonexistent)
        assert count >= 1

        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        inferred = conn.execute("SELECT * FROM runs WHERE source = 'inferred'").fetchall()
        conn.close()
        assert len(inferred) >= 1
