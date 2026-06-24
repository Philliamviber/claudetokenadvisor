"""
PR16: tool_use / tool_result extraction tests.
Verifies command_events, artifacts, and agent_name resolution from Task blocks.
No real transcripts or secrets.
"""
import json
import sqlite3
import tempfile
from pathlib import Path

import pytest

from backend.parser import (
    _extract_tool_uses,
    _extract_tool_errors,
    _normalize_error_sig,
    parse_file,
)
from backend.db import init_db, get_conn

FIXTURE_DIR = Path(__file__).parent / "fixtures"
TOOLS_FIXTURE = FIXTURE_DIR / "session_tools.jsonl"


# ---------------------------------------------------------------------------
# Unit: _normalize_error_sig
# ---------------------------------------------------------------------------

class TestNormalizeErrorSig:
    def test_empty_string(self):
        assert _normalize_error_sig("") == ""

    def test_none_coercion(self):
        # function takes str; ensure empty-like input handled
        assert _normalize_error_sig("") == ""

    def test_strips_unix_path(self):
        sig = _normalize_error_sig("cat: /home/user/project/file.txt: No such file")
        assert "/home/user/project/file.txt" not in sig
        assert "<path>" in sig

    def test_strips_windows_path(self):
        sig = _normalize_error_sig("Error in C:\\Users\\user\\file.py on line 42")
        assert "C:\\Users\\user\\file.py" not in sig

    def test_strips_bare_numbers(self):
        sig = _normalize_error_sig("exit code 127 after 3 retries")
        assert "127" not in sig
        assert "3" not in sig

    def test_same_error_different_paths_yield_same_sig(self):
        sig1 = _normalize_error_sig("cat: /project/a/file.txt: No such file or directory")
        sig2 = _normalize_error_sig("cat: /project/b/other.log: No such file or directory")
        assert sig1 == sig2

    def test_caps_at_200_chars(self):
        long_text = "error: " + "x" * 500
        sig = _normalize_error_sig(long_text)
        assert len(sig) <= 200


# ---------------------------------------------------------------------------
# Unit: _extract_tool_uses
# ---------------------------------------------------------------------------

class TestExtractToolUses:
    def _make_asst_obj(self, content_blocks, uuid="asst-001", session="sess-001", ts="2026-06-20T10:00:00+00:00"):
        return {
            "type": "assistant",
            "uuid": uuid,
            "sessionId": session,
            "timestamp": ts,
            "message": {"content": content_blocks, "model": "claude-sonnet-4-6", "usage": {}},
        }

    def test_bash_block_yields_command_event(self):
        obj = self._make_asst_obj([
            {"type": "tool_use", "id": "tu-bash-1", "name": "Bash", "input": {"command": "ls -la"}}
        ])
        cmd_events, artifacts = _extract_tool_uses(obj, "asst-001", "2026-06-20T10:00:00+00:00")
        assert len(cmd_events) == 1
        ce = cmd_events[0]
        assert ce["tool_name"] == "Bash"
        assert ce["command"] == "ls -la"
        assert ce["agent_name"] is None
        assert ce["tool_use_id"] == "tu-bash-1"

    def test_edit_block_yields_artifact(self):
        obj = self._make_asst_obj([
            {"type": "tool_use", "id": "tu-edit-1", "name": "Edit",
             "input": {"file_path": "/src/main.py", "old_string": "a", "new_string": "b"}}
        ])
        cmd_events, artifacts = _extract_tool_uses(obj, "asst-001", "2026-06-20T10:00:00+00:00")
        assert len(cmd_events) == 0
        assert len(artifacts) == 1
        art = artifacts[0]
        assert art["artifact_type"] == "edit"
        assert art["file_path"] == "/src/main.py"

    def test_write_block_yields_artifact(self):
        obj = self._make_asst_obj([
            {"type": "tool_use", "id": "tu-write-1", "name": "Write",
             "input": {"file_path": "/README.md", "content": "# Hi"}}
        ])
        _, artifacts = _extract_tool_uses(obj, "asst-001", "2026-06-20T10:00:00+00:00")
        assert len(artifacts) == 1
        assert artifacts[0]["artifact_type"] == "write"
        assert artifacts[0]["file_path"] == "/README.md"

    def test_task_block_resolves_agent_name(self):
        obj = self._make_asst_obj([
            {"type": "tool_use", "id": "tu-task-1", "name": "Task",
             "input": {"subagent_type": "code-reviewer", "prompt": "review this"}}
        ])
        cmd_events, artifacts = _extract_tool_uses(obj, "asst-001", "2026-06-20T10:00:00+00:00")
        assert len(cmd_events) == 1
        ce = cmd_events[0]
        assert ce["tool_name"] == "Task"
        assert ce["agent_name"] == "code-reviewer"
        assert ce["command"] is None
        assert len(artifacts) == 0

    def test_mixed_blocks_correctly_partitioned(self):
        obj = self._make_asst_obj([
            {"type": "text", "text": "doing stuff"},
            {"type": "tool_use", "id": "tu-b", "name": "Bash", "input": {"command": "echo hi"}},
            {"type": "tool_use", "id": "tu-e", "name": "Edit",
             "input": {"file_path": "/a.py", "old_string": "x", "new_string": "y"}},
            {"type": "tool_use", "id": "tu-t", "name": "Task",
             "input": {"subagent_type": "implementer", "prompt": "build it"}},
        ])
        cmd_events, artifacts = _extract_tool_uses(obj, "asst-001", "2026-06-20T10:00:00+00:00")
        assert len(cmd_events) == 2   # Bash + Task
        assert len(artifacts) == 1    # Edit
        tool_names = {ce["tool_name"] for ce in cmd_events}
        assert tool_names == {"Bash", "Task"}

    def test_no_tool_use_blocks_returns_empty(self):
        obj = self._make_asst_obj([{"type": "text", "text": "no tools used"}])
        cmd_events, artifacts = _extract_tool_uses(obj, "asst-001", "2026-06-20T10:00:00+00:00")
        assert cmd_events == []
        assert artifacts == []

    def test_bash_command_is_redacted(self):
        obj = self._make_asst_obj([
            {"type": "tool_use", "id": "tu-bash-sec", "name": "Bash",
             "input": {"command": "curl -H 'Authorization: Bearer ghp_ABCDEF1234567890123456789012345678901234'"}}
        ])
        cmd_events, _ = _extract_tool_uses(obj, "asst-001", "2026-06-20T10:00:00+00:00")
        assert len(cmd_events) == 1
        assert "ghp_ABCDEF" not in cmd_events[0]["command"]

    def test_tool_use_missing_id_skipped(self):
        obj = self._make_asst_obj([
            {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}  # no id
        ])
        cmd_events, artifacts = _extract_tool_uses(obj, "asst-001", "2026-06-20T10:00:00+00:00")
        assert cmd_events == []

    def test_string_content_returns_empty(self):
        obj = self._make_asst_obj("just a string response")
        cmd_events, artifacts = _extract_tool_uses(obj, "asst-001", "2026-06-20T10:00:00+00:00")
        assert cmd_events == []
        assert artifacts == []


# ---------------------------------------------------------------------------
# Unit: _extract_tool_errors
# ---------------------------------------------------------------------------

class TestExtractToolErrors:
    def _make_user_obj(self, content_blocks, session="sess-001"):
        return {
            "type": "user",
            "uuid": "user-001",
            "sessionId": session,
            "timestamp": "2026-06-20T10:00:02Z",
            "message": {"content": content_blocks},
        }

    def test_error_tool_result_extracted(self):
        obj = self._make_user_obj([
            {"type": "tool_result", "tool_use_id": "tu-bash-1",
             "content": "bash: command not found", "is_error": True}
        ])
        errors = _extract_tool_errors(obj)
        assert len(errors) == 1
        assert errors[0]["tool_use_id"] == "tu-bash-1"
        assert "command not found" in errors[0]["error_text"]
        assert errors[0]["error_sig"] != ""

    def test_non_error_tool_result_ignored(self):
        obj = self._make_user_obj([
            {"type": "tool_result", "tool_use_id": "tu-ok", "content": "success"}
        ])
        errors = _extract_tool_errors(obj)
        assert errors == []

    def test_list_content_error_extracted(self):
        obj = self._make_user_obj([
            {"type": "tool_result", "tool_use_id": "tu-list-err",
             "content": [{"type": "text", "text": "error: file not found"}],
             "is_error": True}
        ])
        errors = _extract_tool_errors(obj)
        assert len(errors) == 1
        assert "error: file not found" in errors[0]["error_text"]

    def test_missing_tool_use_id_skipped(self):
        obj = self._make_user_obj([
            {"type": "tool_result", "content": "fail", "is_error": True}  # no tool_use_id
        ])
        errors = _extract_tool_errors(obj)
        assert errors == []

    def test_string_content_returns_empty(self):
        obj = self._make_user_obj("plain string message")
        errors = _extract_tool_errors(obj)
        assert errors == []


# ---------------------------------------------------------------------------
# Integration: fixture round-trip through parse_file → DB
# ---------------------------------------------------------------------------

@pytest.fixture()
def tmp_db(tmp_path):
    """Isolated in-memory-like DB using a temp file."""
    import backend.db as db_module
    orig_path = db_module.DB_PATH
    db_path = tmp_path / "test_pr16.db"
    db_module.DB_PATH = db_path
    init_db()
    conn = get_conn()
    yield conn, tmp_path
    conn.close()
    db_module.DB_PATH = orig_path


class TestFixtureRoundTrip:
    def test_command_events_populated(self, tmp_db):
        conn, tmp_path = tmp_db
        parse_file(TOOLS_FIXTURE, conn)
        rows = conn.execute("SELECT * FROM command_events ORDER BY id").fetchall()
        # Expect: tool_bash_01, tool_task_01, tool_bash_02
        assert len(rows) == 3
        tool_names = {r["tool_name"] for r in rows}
        assert "Bash" in tool_names
        assert "Task" in tool_names

    def test_artifacts_populated(self, tmp_db):
        conn, tmp_path = tmp_db
        parse_file(TOOLS_FIXTURE, conn)
        rows = conn.execute("SELECT * FROM artifacts ORDER BY id").fetchall()
        # Expect: tool_edit_01 (Edit), tool_write_01 (Write)
        assert len(rows) == 2
        types = {r["artifact_type"] for r in rows}
        assert "edit" in types
        assert "write" in types

    def test_agent_name_resolved(self, tmp_db):
        conn, tmp_path = tmp_db
        parse_file(TOOLS_FIXTURE, conn)
        row = conn.execute(
            "SELECT agent_name FROM command_events WHERE tool_use_id = 'tool_task_01'"
        ).fetchone()
        assert row is not None
        assert row["agent_name"] == "code-reviewer"

    def test_bash_command_stored(self, tmp_db):
        conn, tmp_path = tmp_db
        parse_file(TOOLS_FIXTURE, conn)
        row = conn.execute(
            "SELECT command FROM command_events WHERE tool_use_id = 'tool_bash_01'"
        ).fetchone()
        assert row is not None
        assert "ls" in row["command"]

    def test_error_text_stored_on_failed_command(self, tmp_db):
        conn, tmp_path = tmp_db
        parse_file(TOOLS_FIXTURE, conn)
        row = conn.execute(
            "SELECT is_error, error_text, error_sig FROM command_events WHERE tool_use_id = 'tool_bash_02'"
        ).fetchone()
        assert row is not None
        assert row["is_error"] == 1
        assert "No such file" in row["error_text"]
        assert row["error_sig"] != ""

    def test_non_error_tool_results_leave_is_error_zero(self, tmp_db):
        conn, tmp_path = tmp_db
        parse_file(TOOLS_FIXTURE, conn)
        row = conn.execute(
            "SELECT is_error FROM command_events WHERE tool_use_id = 'tool_bash_01'"
        ).fetchone()
        assert row is not None
        assert row["is_error"] == 0

    def test_artifact_file_paths_stored(self, tmp_db):
        conn, tmp_path = tmp_db
        parse_file(TOOLS_FIXTURE, conn)
        rows = conn.execute("SELECT file_path FROM artifacts ORDER BY id").fetchall()
        paths = {r["file_path"] for r in rows}
        assert "/home/user/myproject/src/main.py" in paths
        assert "/home/user/myproject/README.md" in paths

    def test_events_table_unaffected(self, tmp_db):
        conn, tmp_path = tmp_db
        parse_file(TOOLS_FIXTURE, conn)
        count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        # 4 user events + 2 assistant events = 6 events in the fixture
        assert count == 6

    def test_session_id_propagated_to_command_events(self, tmp_db):
        conn, tmp_path = tmp_db
        parse_file(TOOLS_FIXTURE, conn)
        rows = conn.execute("SELECT DISTINCT session_id FROM command_events").fetchall()
        assert len(rows) == 1
        assert rows[0]["session_id"] == "sess-tools-01"

    def test_session_id_propagated_to_artifacts(self, tmp_db):
        conn, tmp_path = tmp_db
        parse_file(TOOLS_FIXTURE, conn)
        rows = conn.execute("SELECT DISTINCT session_id FROM artifacts").fetchall()
        assert len(rows) == 1
        assert rows[0]["session_id"] == "sess-tools-01"
