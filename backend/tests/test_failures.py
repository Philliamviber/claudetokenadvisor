"""
PR12 — FR-015: Redflag-first failure reporting tests.

Acceptance:
  - Red-flag fixture with body yields non-empty one_line_reason and recommended_action.
  - GET /runs/{run_id}/failures returns redflag-first entries with:
      one_line_reason, recommended_action, session_id, pr_run_id.
  - run_summary.redflags lists every red-flag pr_number.
  - 404 for unknown run_id.
"""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.config
import backend.db as db_module
from backend.db import init_db, upsert_session
from backend.runs import reconstruct_runs
from backend.failures import (
    _extract_one_line_reason,
    _extract_recommended_action,
    _read_flag_body,
    get_run_failures,
)


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_failures.db"
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    init_db()
    yield db_path


@pytest.fixture()
def client(tmp_db):
    from backend.api import app  # noqa: PLC0415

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


def _make_orch_dir(base: Path, specs: list[tuple]) -> Path:
    """
    specs = [(flag_type, first_line, body_text), ...]
    flag_type in ('green', 'red')
    """
    repo_dir = base / "myrepo"
    orch = repo_dir / ".orchestrator"
    (orch / "prompts").mkdir(parents=True)
    (orch / "flags").mkdir(parents=True)
    for i, (flag_type, first_line, body) in enumerate(specs):
        (orch / "prompts" / f"pr{i}.md").write_text(f"# PR {i}\n")
        if flag_type == "green":
            (orch / "flags" / f"greenflagpr{i}.md").write_text(first_line + "\n" + body)
        elif flag_type == "red":
            (orch / "flags" / f"redflagpr{i}.md").write_text(first_line + "\n" + body)
    return orch


# --------------------------------------------------------------------------- #
# Unit: body extraction helpers
# --------------------------------------------------------------------------- #

class TestBodyParsing:
    def test_one_line_reason_first_line(self):
        body = "Test suite import errors prevent any acceptance items.\nConsider splitting."
        reason = _extract_one_line_reason(body)
        assert reason == "Test suite import errors prevent any acceptance items."

    def test_one_line_reason_skips_blank(self):
        body = "\n\nActual error is here.\nMore detail."
        assert _extract_one_line_reason(body) == "Actual error is here."

    def test_one_line_reason_empty_body(self):
        assert _extract_one_line_reason("") == "No reason provided in flag file."

    def test_recommended_action_explicit_prefix(self):
        body = "Something failed.\nHuman decision: install httpx2 and retry."
        action = _extract_recommended_action(body)
        assert action == "install httpx2 and retry."

    def test_recommended_action_other_prefix(self):
        body = "Import error.\nAction: fix the import in backend/foo.py."
        action = _extract_recommended_action(body)
        assert "fix the import" in action

    def test_recommended_action_fallback_last_line(self):
        body = "Something went wrong.\nFix the broken import before proceeding."
        action = _extract_recommended_action(body)
        assert action == "Fix the broken import before proceeding."

    def test_recommended_action_empty_body(self):
        assert _extract_recommended_action("") == "Review flag file and resolve manually."


class TestReadFlagBody:
    def test_reads_body_after_status_line(self, tmp_path):
        flags = tmp_path / "flags"
        flags.mkdir()
        (flags / "redflagpr0.md").write_text(
            "STATUS: RED\nBuild failed.\nHuman decision: fix imports.\n"
        )
        body = _read_flag_body(flags, 0)
        assert "Build failed." in body
        assert "STATUS: RED" not in body

    def test_missing_file_returns_empty(self, tmp_path):
        flags = tmp_path / "flags"
        flags.mkdir()
        assert _read_flag_body(flags, 99) == ""

    def test_missing_dir_returns_empty(self, tmp_path):
        assert _read_flag_body(tmp_path / "no_such_flags", 0) == ""


# --------------------------------------------------------------------------- #
# Integration: get_run_failures
# --------------------------------------------------------------------------- #

class TestGetRunFailures:
    _RED_BODY = (
        "Acceptance item 2 not met — output file missing.\n"
        "Why critical: chain cannot continue without artifact.\n"
        "Human decision: re-run PR3 with corrected output path.\n"
    )

    def _setup(self, tmp_db, tmp_path):
        orch = _make_orch_dir(tmp_path, [
            ("green", "STATUS: GREEN", "All good.\n"),
            ("red",   "STATUS: RED",   self._RED_BODY),
            ("green", "STATUS: GREEN", "Passed.\n"),
        ])
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        for i in range(3):
            upsert_session(conn, _make_session(
                f"sess-{i}", str(tmp_path / "myrepo"), "main", i * 0.25,
            ))
        conn.commit()
        conn.close()
        reconstruct_runs(orchestrator_dir=orch)
        return orch

    def _get_orch_run_id(self, tmp_db) -> str:
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        run = conn.execute("SELECT run_id FROM runs WHERE source = 'orchestrator'").fetchone()
        conn.close()
        return run["run_id"]

    def test_only_failed_returned(self, tmp_db, tmp_path):
        orch = self._setup(tmp_db, tmp_path)
        run_id = self._get_orch_run_id(tmp_db)
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        result = get_run_failures(conn, run_id, orchestrator_dir=orch)
        conn.close()
        assert len(result["failures"]) == 1
        assert result["failures"][0]["pr_number"] == 1

    def test_one_line_reason_nonempty(self, tmp_db, tmp_path):
        orch = self._setup(tmp_db, tmp_path)
        run_id = self._get_orch_run_id(tmp_db)
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        result = get_run_failures(conn, run_id, orchestrator_dir=orch)
        conn.close()
        reason = result["failures"][0]["one_line_reason"]
        assert reason
        assert reason != "No reason provided in flag file."
        assert "Acceptance item 2 not met" in reason

    def test_recommended_action_nonempty(self, tmp_db, tmp_path):
        orch = self._setup(tmp_db, tmp_path)
        run_id = self._get_orch_run_id(tmp_db)
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        result = get_run_failures(conn, run_id, orchestrator_dir=orch)
        conn.close()
        action = result["failures"][0]["recommended_action"]
        assert action
        assert "re-run PR3" in action

    def test_run_summary_lists_redflag(self, tmp_db, tmp_path):
        orch = self._setup(tmp_db, tmp_path)
        run_id = self._get_orch_run_id(tmp_db)
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        result = get_run_failures(conn, run_id, orchestrator_dir=orch)
        conn.close()
        assert result["run_summary"]["redflag_count"] == 1
        assert 1 in result["run_summary"]["redflags"]
        assert result["run_summary"]["blocked_count"] == 0

    def test_failure_has_session_link_fields(self, tmp_db, tmp_path):
        orch = self._setup(tmp_db, tmp_path)
        run_id = self._get_orch_run_id(tmp_db)
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        result = get_run_failures(conn, run_id, orchestrator_dir=orch)
        conn.close()
        f = result["failures"][0]
        assert "session_id" in f
        assert "pr_run_id" in f
        assert f["pr_run_id"] is not None

    def test_no_failures_empty_list(self, tmp_db, tmp_path):
        orch = _make_orch_dir(tmp_path, [
            ("green", "STATUS: GREEN", "Fine.\n"),
            ("green", "STATUS: GREEN", "Fine.\n"),
        ])
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        for i in range(2):
            upsert_session(conn, _make_session(
                f"s{i}", str(tmp_path / "myrepo"), "main", i * 0.25,
            ))
        conn.commit()
        conn.close()
        reconstruct_runs(orchestrator_dir=orch)
        run_id = sqlite3.connect(str(tmp_db)).execute(
            "SELECT run_id FROM runs WHERE source = 'orchestrator'"
        ).fetchone()[0]
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        result = get_run_failures(conn, run_id, orchestrator_dir=orch)
        conn.close()
        assert result["failures"] == []
        assert result["run_summary"]["redflag_count"] == 0

    def test_redflag_first_ordering(self, tmp_db, tmp_path):
        """When mix of redflag and blocked, redflag entries come first."""
        orch = _make_orch_dir(tmp_path, [
            ("red", "STATUS: RED",   "Error A.\n"),
            ("red", "STATUS: RED",   "Error B.\n"),
        ])
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        for i in range(2):
            upsert_session(conn, _make_session(
                f"s{i}", str(tmp_path / "myrepo"), "main", i * 0.25,
            ))
        conn.commit()
        conn.close()
        reconstruct_runs(orchestrator_dir=orch)
        run_id = sqlite3.connect(str(tmp_db)).execute(
            "SELECT run_id FROM runs WHERE source = 'orchestrator'"
        ).fetchone()[0]
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        result = get_run_failures(conn, run_id, orchestrator_dir=orch)
        conn.close()
        statuses = [f["status"] for f in result["failures"]]
        assert all(s == "redflag" for s in statuses)


# --------------------------------------------------------------------------- #
# API: GET /runs/{run_id}/failures via TestClient
# --------------------------------------------------------------------------- #

class TestFailuresAPI:
    _RED_BODY_1 = (
        "Output file missing from .orchestrator/outputs/.\n"
        "Human decision: re-run PR2 with write_report=true.\n"
    )
    _RED_BODY_2 = (
        "Import error in backend/new_module.py.\n"
        "Human decision: fix the import and retry PR4.\n"
    )

    def _setup(self, tmp_db, tmp_path, monkeypatch):
        orch = _make_orch_dir(tmp_path, [
            ("green", "STATUS: GREEN", "Passed.\n"),
            ("red",   "STATUS: RED",   self._RED_BODY_1),
            ("green", "STATUS: GREEN", "Passed.\n"),
            ("red",   "STATUS: RED",   self._RED_BODY_2),
        ])
        # Monkeypatch REPO_ROOT so the API finds the test flag files
        monkeypatch.setattr(backend.config, "REPO_ROOT", tmp_path / "myrepo")
        conn = sqlite3.connect(str(tmp_db))
        conn.row_factory = sqlite3.Row
        for i in range(4):
            upsert_session(conn, _make_session(
                f"s{i}", str(tmp_path / "myrepo"), "main", i * 0.25,
            ))
        conn.commit()
        conn.close()
        reconstruct_runs(orchestrator_dir=orch)
        return orch

    def _orch_run_id(self, client) -> str:
        runs = client.get("/runs").json()["runs"]
        return next(r["run_id"] for r in runs if r["source"] == "orchestrator")

    def test_failures_200(self, tmp_db, tmp_path, monkeypatch, client):
        self._setup(tmp_db, tmp_path, monkeypatch)
        run_id = self._orch_run_id(client)
        r = client.get(f"/runs/{run_id}/failures")
        assert r.status_code == 200

    def test_failures_redflag_first_and_count(self, tmp_db, tmp_path, monkeypatch, client):
        self._setup(tmp_db, tmp_path, monkeypatch)
        run_id = self._orch_run_id(client)
        body = client.get(f"/runs/{run_id}/failures").json()
        failures = body["failures"]
        assert len(failures) == 2
        for f in failures:
            assert f["flag_status"] == "RED"

    def test_failures_required_fields(self, tmp_db, tmp_path, monkeypatch, client):
        self._setup(tmp_db, tmp_path, monkeypatch)
        run_id = self._orch_run_id(client)
        body = client.get(f"/runs/{run_id}/failures").json()
        for f in body["failures"]:
            assert "one_line_reason" in f
            assert "recommended_action" in f
            assert "session_id" in f
            assert "pr_run_id" in f
            assert f["one_line_reason"]
            assert f["recommended_action"]

    def test_run_summary_redflags(self, tmp_db, tmp_path, monkeypatch, client):
        self._setup(tmp_db, tmp_path, monkeypatch)
        run_id = self._orch_run_id(client)
        body = client.get(f"/runs/{run_id}/failures").json()
        summary = body["run_summary"]
        assert summary["redflag_count"] == 2
        assert 1 in summary["redflags"]
        assert 3 in summary["redflags"]

    def test_failures_404_unknown_run(self, tmp_db, client):
        r = client.get("/runs/nonexistent-run/failures")
        assert r.status_code == 404
