"""
Tests for PR3: incremental rebuild (BUG-1) and ingest lock (BUG-6).

Acceptance criteria:
  - Full-vs-incremental reconciliation test passes.
  - Concurrent ingest returns 409, not corruption or `database is locked`.
"""
import pytest
from unittest.mock import patch

import backend.db as db_module
from backend.db import init_db, upsert_event, get_conn
from backend.sessions import rebuild_all, incremental_rebuild


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def test_db(tmp_path, monkeypatch):
    """Redirect DB_PATH to a temp file for test isolation."""
    db_file = tmp_path / "advisor_test.db"
    monkeypatch.setattr(db_module, "DB_PATH", db_file)
    init_db()
    return db_file


# ── event factories ──────────────────────────────────────────────────────────

def _user(uuid, session, ts, file_path="test.jsonl"):
    return {
        "uuid": uuid, "request_id": None, "session_id": session,
        "file_path": file_path, "event_type": "user", "timestamp": ts,
        "model": None, "is_sidechain": 0, "cwd": None, "git_branch": None,
        "version": None, "entrypoint": None, "user_type": None, "parent_uuid": None,
        "input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
        "cache_write_5m_tokens": 0, "cache_write_1h_tokens": 0,
        "notional_cost": None, "user_text": "hello", "raw_json": "{}",
    }


def _assistant(uuid, session, ts, input_tokens=100, output_tokens=50, file_path="test.jsonl"):
    return {
        "uuid": uuid, "request_id": None, "session_id": session,
        "file_path": file_path, "event_type": "assistant", "timestamp": ts,
        "model": "claude-sonnet-4-6", "is_sidechain": 0, "cwd": None,
        "git_branch": None, "version": None, "entrypoint": None,
        "user_type": None, "parent_uuid": None,
        "input_tokens": input_tokens, "output_tokens": output_tokens,
        "cache_read_input_tokens": 0, "cache_write_5m_tokens": 0,
        "cache_write_1h_tokens": 0, "notional_cost": 0.001, "user_text": None,
        "raw_json": "{}",
    }


# ── helpers ───────────────────────────────────────────────────────────────────

def _insert(events):
    conn = get_conn()
    try:
        for ev in events:
            upsert_event(conn, ev)
        conn.commit()
    finally:
        conn.close()


def _snapshot():
    """Return (sessions_dict, prompts_dict, windows_dict) keyed by PK."""
    conn = get_conn()
    try:
        sessions = {r["session_id"]: dict(r) for r in conn.execute("SELECT * FROM sessions").fetchall()}
        prompts  = {r["prompt_uuid"]: dict(r) for r in conn.execute("SELECT * FROM prompts").fetchall()}
        windows  = {r["window_id"]: dict(r) for r in conn.execute("SELECT * FROM windows").fetchall()}
        return sessions, prompts, windows
    finally:
        conn.close()


def _clear_derived(conn):
    conn.executescript("DELETE FROM sessions; DELETE FROM prompts; DELETE FROM windows;")
    conn.commit()


# ── reconciliation tests ─────────────────────────────────────────────────────

class TestReconciliation:

    def test_single_session_matches_full_rebuild(self, test_db):
        """Incremental rebuild produces identical results to rebuild_all for one session."""
        events = [
            _user("u1", "sess-A", "2026-06-01T10:00:00.000000+00:00"),
            _assistant("a1", "sess-A", "2026-06-01T10:01:00.000000+00:00", input_tokens=200),
            _user("u2", "sess-A", "2026-06-01T10:05:00.000000+00:00"),
            _assistant("a2", "sess-A", "2026-06-01T10:06:00.000000+00:00", input_tokens=300),
        ]
        _insert(events)

        rebuild_all()
        full_s, full_p, full_w = _snapshot()

        conn = get_conn()
        try:
            _clear_derived(conn)
        finally:
            conn.close()

        incremental_rebuild(events)
        inc_s, inc_p, inc_w = _snapshot()

        # Session key sets and aggregates match
        assert set(inc_s) == set(full_s)
        for sid in full_s:
            assert inc_s[sid]["event_count"]        == full_s[sid]["event_count"]
            assert inc_s[sid]["total_input_tokens"] == full_s[sid]["total_input_tokens"]

        # Prompt key sets and window assignments match
        assert set(inc_p) == set(full_p)
        for uuid in full_p:
            assert inc_p[uuid]["total_input_tokens"] == full_p[uuid]["total_input_tokens"]
            assert inc_p[uuid]["window_id"]          == full_p[uuid]["window_id"]

        # Window key sets and totals match
        assert set(inc_w) == set(full_w)
        for wid in full_w:
            assert inc_w[wid]["prompt_count"]        == full_w[wid]["prompt_count"]
            assert inc_w[wid]["total_input_tokens"]  == full_w[wid]["total_input_tokens"]

    def test_two_sessions_match_full_rebuild(self, test_db):
        """Multi-session: incremental gives the same sessions/prompts/windows as rebuild_all."""
        events = [
            _user("u1",   "sess-A", "2026-06-01T10:00:00.000000+00:00"),
            _assistant("a1", "sess-A", "2026-06-01T10:01:00.000000+00:00"),
            _user("u2",   "sess-B", "2026-06-01T11:00:00.000000+00:00"),
            _assistant("a2", "sess-B", "2026-06-01T11:01:00.000000+00:00"),
        ]
        _insert(events)

        rebuild_all()
        full_s, full_p, full_w = _snapshot()

        conn = get_conn()
        try:
            _clear_derived(conn)
        finally:
            conn.close()

        incremental_rebuild(events)
        inc_s, inc_p, inc_w = _snapshot()

        assert set(inc_s) == set(full_s)
        assert set(inc_p) == set(full_p)
        assert set(inc_w) == set(full_w)

    def test_incremental_only_updates_touched_session(self, test_db):
        """Adding events to sess-A does not alter sess-B's prompt or window assignment."""
        base_events = [
            _user("u1",   "sess-A", "2026-06-01T10:00:00.000000+00:00"),
            _assistant("a1", "sess-A", "2026-06-01T10:01:00.000000+00:00"),
            _user("u2",   "sess-B", "2026-06-01T11:00:00.000000+00:00"),
            _assistant("a2", "sess-B", "2026-06-01T11:01:00.000000+00:00"),
        ]
        _insert(base_events)
        rebuild_all()

        _, prompts_before, _ = _snapshot()
        b_prompt_before = prompts_before["u2"]

        # New events for sess-A only
        new_events = [
            _user("u3",   "sess-A", "2026-06-01T10:10:00.000000+00:00"),
            _assistant("a3", "sess-A", "2026-06-01T10:11:00.000000+00:00", input_tokens=999),
        ]
        _insert(new_events)
        incremental_rebuild(new_events)

        _, prompts_after, _ = _snapshot()

        # sess-B prompt unchanged
        b_prompt_after = prompts_after["u2"]
        assert b_prompt_after["total_input_tokens"] == b_prompt_before["total_input_tokens"]
        assert b_prompt_after["window_id"]          == b_prompt_before["window_id"]

        # sess-A gained new prompt
        assert "u3" in prompts_after
        assert prompts_after["u3"]["total_input_tokens"] == 999

    def test_empty_new_events_is_noop(self, test_db):
        """incremental_rebuild([]) returns zeros and leaves DB untouched."""
        events = [
            _user("u1", "sess-A", "2026-06-01T10:00:00.000000+00:00"),
        ]
        _insert(events)
        rebuild_all()
        s_before, _, _ = _snapshot()

        result = incremental_rebuild([])

        assert result == {"sessions": 0, "prompts": 0, "windows": 0}
        s_after, _, _ = _snapshot()
        assert s_before.keys() == s_after.keys()

    def test_window_assignment_consistent_after_incremental(self, test_db):
        """
        Prompts that fall within the same 5-hour window get the same window_id
        whether placed there by rebuild_all or incremental_rebuild.
        """
        events = [
            _user("u1", "sess-A", "2026-06-01T10:00:00.000000+00:00"),
            _assistant("a1", "sess-A", "2026-06-01T10:01:00.000000+00:00"),
            # same window (only 30 min gap)
            _user("u2", "sess-A", "2026-06-01T10:30:00.000000+00:00"),
            _assistant("a2", "sess-A", "2026-06-01T10:31:00.000000+00:00"),
        ]
        _insert(events)

        rebuild_all()
        _, full_p, full_w = _snapshot()

        # Both prompts should share one window
        assert len(full_w) == 1
        assert full_p["u1"]["window_id"] == full_p["u2"]["window_id"]

        # Clear and run incremental
        conn = get_conn()
        try:
            _clear_derived(conn)
        finally:
            conn.close()

        incremental_rebuild(events)
        _, inc_p, inc_w = _snapshot()

        assert len(inc_w) == 1
        assert inc_p["u1"]["window_id"] == inc_p["u2"]["window_id"]
        assert inc_p["u1"]["window_id"] == full_p["u1"]["window_id"]


# ── ingest lock tests ─────────────────────────────────────────────────────────

class TestIngestLock:

    def test_lock_exists_on_api_module(self):
        """_INGEST_LOCK is a threading.Lock on the api module."""
        import threading
        import backend.api as api_module
        assert isinstance(api_module._INGEST_LOCK, type(threading.Lock()))

    def test_second_acquire_fails_when_locked(self):
        """_INGEST_LOCK is non-reentrant: a held lock cannot be re-acquired."""
        import backend.api as api_module
        lock = api_module._INGEST_LOCK
        lock.acquire()
        try:
            assert lock.acquire(blocking=False) is False
        finally:
            lock.release()

    def test_trigger_ingest_returns_409_when_lock_held(self, test_db):
        """Route handler raises HTTP 409 when _INGEST_LOCK is already held."""
        import backend.api as api_module
        from fastapi import HTTPException

        api_module._INGEST_LOCK.acquire()
        try:
            with pytest.raises(HTTPException) as exc_info:
                api_module.trigger_ingest()
            assert exc_info.value.status_code == 409
            assert "already in progress" in exc_info.value.detail.lower()
        finally:
            api_module._INGEST_LOCK.release()

    def test_trigger_force_reparse_returns_409_when_lock_held(self, test_db):
        """Force-reparse also returns 409 when the lock is held."""
        import backend.api as api_module
        from fastapi import HTTPException

        api_module._INGEST_LOCK.acquire()
        try:
            with pytest.raises(HTTPException) as exc_info:
                api_module.trigger_force_reparse()
            assert exc_info.value.status_code == 409
        finally:
            api_module._INGEST_LOCK.release()

    def test_lock_released_after_successful_ingest(self, test_db):
        """After a successful ingest call the lock is free for a subsequent call."""
        import backend.api as api_module

        with (
            patch("backend.api.parse_all", return_value=[]),
            patch("backend.api.incremental_rebuild", return_value={"sessions": 0, "prompts": 0, "windows": 0}),
        ):
            api_module.trigger_ingest()

        # Lock must be released; a second immediate call must not 409
        assert not api_module._INGEST_LOCK.locked()

    def test_lock_released_after_ingest_exception(self, test_db):
        """Even if ingest raises, the lock is released."""
        import backend.api as api_module
        from fastapi import HTTPException

        with patch("backend.api.parse_all", side_effect=RuntimeError("boom")):
            with pytest.raises(HTTPException) as exc_info:
                api_module.trigger_ingest()
            assert exc_info.value.status_code == 500

        assert not api_module._INGEST_LOCK.locked()

    def test_concurrent_threads_only_one_proceeds(self, test_db):
        """
        Two concurrent ingest calls: one holds the lock while parsing; the other
        returns 409 immediately.  No DB corruption, no 'database is locked' error.
        """
        import backend.api as api_module
        import threading
        from fastapi import HTTPException

        results = []
        slow_started = threading.Event()
        allow_slow   = threading.Event()

        def slow_parse(force_reparse=False):
            slow_started.set()   # signal: lock is now held
            allow_slow.wait(timeout=5)
            return []

        def call_ingest():
            try:
                with patch("backend.api.parse_all", side_effect=slow_parse):
                    with patch("backend.api.incremental_rebuild",
                               return_value={"sessions": 0, "prompts": 0, "windows": 0}):
                        api_module.trigger_ingest()
                        results.append(200)
            except HTTPException as exc:
                results.append(exc.status_code)

        t1 = threading.Thread(target=call_ingest)
        t1.start()

        # Wait until t1 has acquired the lock and entered slow_parse
        slow_started.wait(timeout=5)

        # Second call: lock is held by t1 → must return 409
        try:
            api_module.trigger_ingest()
            results.append(200)
        except HTTPException as exc:
            results.append(exc.status_code)
        finally:
            allow_slow.set()  # unblock t1

        t1.join(timeout=5)

        assert 409 in results, f"Expected a 409 among {results}"
        assert 200 in results, f"Expected a 200 among {results}"
