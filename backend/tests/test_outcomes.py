"""
PR3 — FR-009: Outcome tracking tests.

Acceptance:
  - Green flag file → flag_status=GREEN, status=success
  - Red flag file → flag_status=RED, status=redflag
  - Missing flag file → flag_status=unknown, status=unknown
  - Malformed flag file (no STATUS: line) → unknown/unknown
  - GET /runs/{run_id} returns per-PR status in {success, redflag, blocked, unknown}
  - GET /runs/{run_id} returns non-null cost_per_successful_pr when at least one green PR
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
from backend.runs import _parse_flag_file, reconstruct_runs


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_outcomes.db"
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


def _make_session(session_id, cwd, branch, start_offset_h, cost=0.05, tokens=500):
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    start = base + timedelta(hours=start_offset_h)
    end = start + timedelta(minutes=10)
    return {
        "session_id": session_id,
        "file_path": f"/tmp/{session_id}.jsonl",
        "cwd": cwd,
        "git_branch": branch,
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "event_count": 3,
        "total_input_tokens": tokens // 2,
        "total_output_tokens": tokens // 2,
        "total_cache_read_tokens": 0,
        "total_cache_write_5m_tokens": 0,
        "total_cache_write_1h_tokens": 0,
        "notional_cost": cost,
        "is_lifecycle": 0,
    }


def _make_orch_dir(tmp_path: Path, specs: list[tuple[str, str]]) -> Path:
    """
    specs is a list of (flag_type, status_line) per PR, e.g.:
      [("green", "STATUS: GREEN"), ("red", "STATUS: RED"), ("missing", "")]
    Returns the .orchestrator dir.
    """
    repo_dir = tmp_path / "myrepo"
    orch = repo_dir / ".orchestrator"
    (orch / "prompts").mkdir(parents=True)
    (orch / "flags").mkdir(parents=True)
    for i, (flag_type, content) in enumerate(specs):
        (orch / "prompts" / f"pr{i}.md").write_text(f"# PR {i}\n")
        if flag_type == "green":
            (orch / "flags" / f"greenflagpr{i}.md").write_text(content + "\n")
        elif flag_type == "red":
            (orch / "flags" / f"redflagpr{i}.md").write_text(content + "\n")
        elif flag_type == "malformed":
            (orch / "flags" / f"greenflagpr{i}.md").write_text(content + "\n")
        # "missing" → no file written
    return orch


# ---------------------------------------------------------------------------
# Unit tests: _parse_flag_file
# ---------------------------------------------------------------------------

class TestParseFlagFile:
    def test_green_flag_returns_success(self, tmp_path):
        flags = tmp_path / "flags"
        flags.mkdir()
        (flags / "greenflagpr0.md").write_text("STATUS: GREEN\nsome details\n")
        flag_status, status = _parse_flag_file(flags, 0)
        assert flag_status == "GREEN"
        assert status == "success"

    def test_red_flag_returns_redflag(self, tmp_path):
        flags = tmp_path / "flags"
        flags.mkdir()
        (flags / "redflagpr0.md").write_text("STATUS: RED\nblocker details\n")
        flag_status, status = _parse_flag_file(flags, 0)
        assert flag_status == "RED"
        assert status == "redflag"

    def test_missing_file_returns_unknown(self, tmp_path):
        flags = tmp_path / "flags"
        flags.mkdir()
        # No file written for pr0
        flag_status, status = _parse_flag_file(flags, 0)
        assert flag_status == "unknown"
        assert status == "unknown"

    def test_empty_file_returns_unknown(self, tmp_path):
        flags = tmp_path / "flags"
        flags.mkdir()
        (flags / "greenflagpr0.md").write_text("")
        flag_status, status = _parse_flag_file(flags, 0)
        assert flag_status == "unknown"
        assert status == "unknown"

    def test_malformed_first_line_returns_unknown(self, tmp_path):
        flags = tmp_path / "flags"
        flags.mkdir()
        (flags / "greenflagpr0.md").write_text("not a status line\nSTATUS: GREEN\n")
        flag_status, status = _parse_flag_file(flags, 0)
        assert flag_status == "unknown"
        assert status == "unknown"

    def test_blocked_marker_returns_blocked(self, tmp_path):
        flags = tmp_path / "flags"
        flags.mkdir()
        (flags / "greenflagpr0.md").write_text("STATUS: BLOCKED\ndetails\n")
        flag_status, status = _parse_flag_file(flags, 0)
        assert flag_status == "unknown"
        assert status == "blocked"

    def test_case_insensitive_status(self, tmp_path):
        flags = tmp_path / "flags"
        flags.mkdir()
        (flags / "greenflagpr5.md").write_text("status: green\n")
        flag_status, status = _parse_flag_file(flags, 5)
        assert flag_status == "GREEN"
        assert status == "success"

    def test_nonexistent_flags_dir_returns_unknown(self, tmp_path):
        flags = tmp_path / "no_such_flags"
        flag_status, status = _parse_flag_file(flags, 0)
        assert flag_status == "unknown"
        assert status == "unknown"


# ---------------------------------------------------------------------------
# Integration: reconstruct_runs maps flag content → pr_runs.status
# ---------------------------------------------------------------------------

class TestOutcomeIntegration:
    def _seed_sessions(self, tmp_db, repo, count):
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        for i in range(count):
            upsert_session(conn, _make_session(
                f"sess-{i}", f"/home/user/{repo}", "main", i * 0.25,
                cost=0.10 * (i + 1),
            ))
        conn.commit()
        conn.close()

    def test_green_pr_gets_success_status(self, tmp_db, tmp_path):
        self._seed_sessions(tmp_db, "myrepo", 2)
        orch = _make_orch_dir(tmp_path, [
            ("green", "STATUS: GREEN"),
            ("green", "STATUS: GREEN"),
        ])
        reconstruct_runs(orchestrator_dir=orch)

        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT status FROM pr_runs").fetchall()
        conn.close()
        assert all(r["status"] == "success" for r in rows)

    def test_red_pr_gets_redflag_status(self, tmp_db, tmp_path):
        self._seed_sessions(tmp_db, "myrepo", 1)
        orch = _make_orch_dir(tmp_path, [("red", "STATUS: RED")])
        reconstruct_runs(orchestrator_dir=orch)

        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT status FROM pr_runs").fetchone()
        conn.close()
        assert row["status"] == "redflag"

    def test_missing_flag_pr_gets_unknown_status(self, tmp_db, tmp_path):
        self._seed_sessions(tmp_db, "myrepo", 1)
        orch = _make_orch_dir(tmp_path, [("missing", "")])
        reconstruct_runs(orchestrator_dir=orch)

        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT status FROM pr_runs").fetchone()
        conn.close()
        assert row["status"] == "unknown"

    def test_mixed_statuses(self, tmp_db, tmp_path):
        self._seed_sessions(tmp_db, "myrepo", 3)
        orch = _make_orch_dir(tmp_path, [
            ("green", "STATUS: GREEN"),
            ("red",   "STATUS: RED"),
            ("missing", ""),
        ])
        reconstruct_runs(orchestrator_dir=orch)

        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT pr_number, status FROM pr_runs ORDER BY pr_number"
        ).fetchall()
        conn.close()
        statuses = [r["status"] for r in rows]
        assert statuses == ["success", "redflag", "unknown"]


# ---------------------------------------------------------------------------
# API tests: GET /runs/{run_id} outcomes block
# ---------------------------------------------------------------------------

class TestOutcomesAPI:
    def _setup_run(self, tmp_db, tmp_path, specs):
        repo = "myrepo"
        count = len(specs)
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        for i in range(count):
            upsert_session(conn, _make_session(
                f"sess-{i}", f"/home/user/{repo}", "main", i * 0.25,
                cost=round(0.10 * (i + 1), 4),
            ))
        conn.commit()
        conn.close()

        orch = _make_orch_dir(tmp_path, specs)
        reconstruct_runs(orchestrator_dir=orch)

    def test_outcomes_block_present(self, tmp_db, tmp_path, client):
        self._setup_run(tmp_db, tmp_path, [("green", "STATUS: GREEN")])
        runs = client.get("/runs").json()["runs"]
        run_id = runs[0]["run_id"]
        body = client.get(f"/runs/{run_id}").json()
        assert "outcomes" in body

    def test_outcomes_counts_by_status(self, tmp_db, tmp_path, client):
        self._setup_run(tmp_db, tmp_path, [
            ("green", "STATUS: GREEN"),
            ("red",   "STATUS: RED"),
            ("missing", ""),
        ])
        runs = client.get("/runs").json()["runs"]
        orch_run = next(r for r in runs if r["source"] == "orchestrator")
        body = client.get(f"/runs/{orch_run['run_id']}").json()
        counts = body["outcomes"]["counts"]
        assert counts["success"] == 1
        assert counts["redflag"] == 1
        assert counts["unknown"] == 1

    def test_pr_status_in_response(self, tmp_db, tmp_path, client):
        self._setup_run(tmp_db, tmp_path, [
            ("green", "STATUS: GREEN"),
            ("red",   "STATUS: RED"),
        ])
        runs = client.get("/runs").json()["runs"]
        orch_run = next(r for r in runs if r["source"] == "orchestrator")
        body = client.get(f"/runs/{orch_run['run_id']}").json()
        statuses = {pr["pr_number"]: pr["status"] for pr in body["pr_runs"]}
        assert statuses[0] == "success"
        assert statuses[1] == "redflag"

    def test_cost_per_successful_pr_non_null_when_green_exists(self, tmp_db, tmp_path, client):
        self._setup_run(tmp_db, tmp_path, [
            ("green", "STATUS: GREEN"),
            ("red",   "STATUS: RED"),
        ])
        runs = client.get("/runs").json()["runs"]
        orch_run = next(r for r in runs if r["source"] == "orchestrator")
        body = client.get(f"/runs/{orch_run['run_id']}").json()
        assert body["outcomes"]["cost_per_successful_pr"] is not None
        assert body["outcomes"]["cost_per_successful_pr"] > 0

    def test_cost_per_failed_pr_non_null_when_red_exists(self, tmp_db, tmp_path, client):
        self._setup_run(tmp_db, tmp_path, [
            ("red", "STATUS: RED"),
        ])
        runs = client.get("/runs").json()["runs"]
        orch_run = next(r for r in runs if r["source"] == "orchestrator")
        body = client.get(f"/runs/{orch_run['run_id']}").json()
        assert body["outcomes"]["cost_per_failed_pr"] is not None

    def test_cost_per_successful_pr_null_when_no_green(self, tmp_db, tmp_path, client):
        self._setup_run(tmp_db, tmp_path, [
            ("red", "STATUS: RED"),
            ("missing", ""),
        ])
        runs = client.get("/runs").json()["runs"]
        orch_run = next(r for r in runs if r["source"] == "orchestrator")
        body = client.get(f"/runs/{orch_run['run_id']}").json()
        assert body["outcomes"]["cost_per_successful_pr"] is None

    def test_cost_math_correct(self, tmp_db, tmp_path, client):
        # 2 green PRs at costs 0.10 and 0.20 → cost_per_successful = 0.15
        specs = [
            ("green", "STATUS: GREEN"),
            ("green", "STATUS: GREEN"),
        ]
        self._setup_run(tmp_db, tmp_path, specs)
        runs = client.get("/runs").json()["runs"]
        orch_run = next(r for r in runs if r["source"] == "orchestrator")
        body = client.get(f"/runs/{orch_run['run_id']}").json()

        pr_costs = [pr["notional_cost"] for pr in body["pr_runs"] if pr["status"] == "success"]
        expected = sum(pr_costs) / len(pr_costs)
        assert abs(body["outcomes"]["cost_per_successful_pr"] - expected) < 1e-4
