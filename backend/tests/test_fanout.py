"""
Tests for PR14: subagent multiplier, fan-out count, per-subagent cost bars, fan-out tree.

Acceptance criteria:
  - multiplier matches a hand-computed fixture
  - tree renders parent→children correctly
  - warnings fire at thresholds
"""
import pytest
from fastapi.testclient import TestClient

import backend.db as db_module
from backend.db import init_db, upsert_event, get_conn
from backend.sessions import rebuild_all
from backend.api import app

# ── UUIDs ──────────────────────────────────────────────────────────────────────

PARENT_UUID = "aa000000-1111-2222-3333-aabbccddeeff"
SUB_UUID_A  = "bb000000-3333-4444-5555-666677778888"
SUB_UUID_B  = "cc000000-5555-6666-7777-888899990000"

PARENT_FILE = f"/home/user/.claude/projects/encoded/session.jsonl"
SUB_FILE_A  = f"/home/user/.claude/projects/encoded/{PARENT_UUID}/subagents/agent-0.jsonl"
SUB_FILE_B  = f"/home/user/.claude/projects/encoded/{PARENT_UUID}/subagents/agent-1.jsonl"

# Hand-computed costs (matches notional_cost values set on events):
#   parent direct turn: notional_cost=0.001
#   subagent A turn:    notional_cost=0.002
#   subagent B turn:    notional_cost=0.001
#   total_cost = 0.004, subagent_total = 0.003, parent_only = 0.001
#   multiplier = 0.004 / 0.001 = 4.0

PARENT_DIRECT_COST = 0.001
SUB_A_COST         = 0.002
SUB_B_COST         = 0.001
TOTAL_COST         = PARENT_DIRECT_COST + SUB_A_COST + SUB_B_COST  # 0.004
SUB_TOTAL_COST     = SUB_A_COST + SUB_B_COST                        # 0.003
EXPECTED_MULTIPLIER = TOTAL_COST / PARENT_DIRECT_COST               # 4.0


# ── helpers ────────────────────────────────────────────────────────────────────

def _ev(uuid, session, ts, event_type, is_sidechain, file_path, cost=None,
        input_tokens=100, output_tokens=50, model="claude-sonnet-4-6"):
    return {
        "uuid": uuid, "request_id": None, "session_id": session,
        "file_path": file_path, "event_type": event_type, "timestamp": ts,
        "model": model if event_type == "assistant" else None,
        "is_sidechain": is_sidechain,
        "cwd": "/repo", "git_branch": "main",
        "version": None, "entrypoint": None, "user_type": None, "parent_uuid": None,
        "input_tokens": input_tokens if event_type == "assistant" else 0,
        "output_tokens": output_tokens if event_type == "assistant" else 0,
        "cache_read_input_tokens": 0,
        "cache_write_5m_tokens": 0, "cache_write_1h_tokens": 0,
        "notional_cost": cost, "user_text": "test prompt" if event_type == "user" else None,
        "raw_json": "{}",
    }


def _insert(events):
    conn = get_conn()
    try:
        for ev in events:
            upsert_event(conn, ev)
        conn.commit()
    finally:
        conn.close()


# ── fixtures ───────────────────────────────────────────────────────────────────

@pytest.fixture
def test_db(tmp_path, monkeypatch):
    db_file = tmp_path / "advisor_test.db"
    monkeypatch.setattr(db_module, "DB_PATH", db_file)
    init_db()
    return db_file


@pytest.fixture
def client(test_db):
    return TestClient(app)


def _build_two_agent_fixture():
    """
    One parent prompt with two subagents.
    parent direct: 0.001  (100 in, 50 out)
    subagent A:    0.002  (200 in, 100 out)
    subagent B:    0.001  (100 in, 50 out)
    total:         0.004
    """
    return [
        # Parent session
        _ev("u1", PARENT_UUID, "2024-01-01T10:00:00+00:00", "user",      0, PARENT_FILE),
        _ev("a1", PARENT_UUID, "2024-01-01T10:00:01+00:00", "assistant", 0, PARENT_FILE,
            cost=PARENT_DIRECT_COST, input_tokens=100, output_tokens=50),
        # Subagent A
        _ev("su1", SUB_UUID_A, "2024-01-01T10:00:02+00:00", "user",      1, SUB_FILE_A),
        _ev("sa1", SUB_UUID_A, "2024-01-01T10:00:03+00:00", "assistant", 1, SUB_FILE_A,
            cost=SUB_A_COST, input_tokens=200, output_tokens=100),
        # Subagent B
        _ev("su2", SUB_UUID_B, "2024-01-01T10:00:04+00:00", "user",      1, SUB_FILE_B),
        _ev("sa2", SUB_UUID_B, "2024-01-01T10:00:05+00:00", "assistant", 1, SUB_FILE_B,
            cost=SUB_B_COST, input_tokens=100, output_tokens=50),
    ]


# ── tests ──────────────────────────────────────────────────────────────────────

class TestFanoutMultiplier:
    """Multiplier = total_cost / parent_only_cost matches hand-computed fixture."""

    def test_multiplier_matches_fixture(self, client, test_db):
        _insert(_build_two_agent_fixture())
        rebuild_all()

        resp = client.get(f"/prompts/u1/fanout")
        assert resp.status_code == 200
        data = resp.json()

        assert data["has_subagents"] is True
        assert data["fanout_count"] == 2

        # Hand-computed values
        assert abs(data["total_cost"] - TOTAL_COST) < 1e-6
        assert abs(data["subagent_total_cost"] - SUB_TOTAL_COST) < 1e-6
        assert abs(data["parent_only_cost"] - PARENT_DIRECT_COST) < 1e-6
        assert abs(data["multiplier"] - EXPECTED_MULTIPLIER) < 0.01  # 4.0

    def test_no_subagents_returns_multiplier_one(self, client, test_db):
        _insert([
            _ev("u2", PARENT_UUID, "2024-01-02T10:00:00+00:00", "user",      0, PARENT_FILE),
            _ev("a2", PARENT_UUID, "2024-01-02T10:00:01+00:00", "assistant", 0, PARENT_FILE,
                cost=0.001),
        ])
        rebuild_all()

        resp = client.get("/prompts/u2/fanout")
        assert resp.status_code == 200
        data = resp.json()

        assert data["has_subagents"] is False
        assert data["fanout_count"] == 0
        assert data["multiplier"] == 1.0


class TestFanoutTree:
    """Tree renders parent→children correctly."""

    def test_tree_structure(self, client, test_db):
        _insert(_build_two_agent_fixture())
        rebuild_all()

        resp = client.get("/prompts/u1/fanout")
        assert resp.status_code == 200
        data = resp.json()

        tree = data["tree"]
        assert tree["id"] == PARENT_UUID
        assert tree["label"] == "Parent"
        assert len(tree["children"]) == 2

        child_labels = {c["label"] for c in tree["children"]}
        assert "Agent 0" in child_labels
        assert "Agent 1" in child_labels

    def test_child_costs_sum_to_subagent_total(self, client, test_db):
        _insert(_build_two_agent_fixture())
        rebuild_all()

        resp = client.get("/prompts/u1/fanout")
        assert resp.status_code == 200
        data = resp.json()

        child_cost_sum = sum(c["notional_cost"] for c in data["tree"]["children"])
        assert abs(child_cost_sum - data["subagent_total_cost"]) < 1e-6

    def test_cost_pct_sums_near_100(self, client, test_db):
        _insert(_build_two_agent_fixture())
        rebuild_all()

        resp = client.get("/prompts/u1/fanout")
        assert resp.status_code == 200
        data = resp.json()

        child_pct_sum = sum(c["cost_pct"] for c in data["tree"]["children"])
        # Subagents account for 75% of total; parent direct = 25%
        assert abs(child_pct_sum - 75.0) < 0.2


class TestFanoutWarnings:
    """Warnings fire at the correct thresholds."""

    def test_no_warning_below_threshold(self, client, test_db):
        # multiplier 4.0 → high warning; let's use a fixture just below 2.0
        events = [
            _ev("u3", PARENT_UUID, "2024-01-03T10:00:00+00:00", "user",      0, PARENT_FILE),
            _ev("a3", PARENT_UUID, "2024-01-03T10:00:01+00:00", "assistant", 0, PARENT_FILE,
                cost=0.0015),
            _ev("su3", SUB_UUID_A, "2024-01-03T10:00:02+00:00", "user",      1, SUB_FILE_A),
            _ev("sa3", SUB_UUID_A, "2024-01-03T10:00:03+00:00", "assistant", 1, SUB_FILE_A,
                cost=0.0005),
        ]
        _insert(events)
        rebuild_all()

        resp = client.get("/prompts/u3/fanout")
        assert resp.status_code == 200
        data = resp.json()
        # total=0.002, parent_only=0.0015, multiplier≈1.33 → no warning
        assert data["warnings"] == []

    def test_medium_warning_at_2x(self, client, test_db):
        # parent_only=0.001, subagent=0.001 → total=0.002, multiplier=2.0 → medium warning
        events = [
            _ev("u4", PARENT_UUID, "2024-01-04T10:00:00+00:00", "user",      0, PARENT_FILE),
            _ev("a4", PARENT_UUID, "2024-01-04T10:00:01+00:00", "assistant", 0, PARENT_FILE,
                cost=0.001),
            _ev("su4", SUB_UUID_A, "2024-01-04T10:00:02+00:00", "user",      1, SUB_FILE_A),
            _ev("sa4", SUB_UUID_A, "2024-01-04T10:00:03+00:00", "assistant", 1, SUB_FILE_A,
                cost=0.001),
        ]
        _insert(events)
        rebuild_all()

        resp = client.get("/prompts/u4/fanout")
        assert resp.status_code == 200
        data = resp.json()
        levels = [w["level"] for w in data["warnings"]]
        assert "medium" in levels

    def test_high_warning_at_3x(self, client, test_db):
        # parent_only=0.001, subagent=0.002 → total=0.003, multiplier=3.0 → high warning
        events = [
            _ev("u5", PARENT_UUID, "2024-01-05T10:00:00+00:00", "user",      0, PARENT_FILE),
            _ev("a5", PARENT_UUID, "2024-01-05T10:00:01+00:00", "assistant", 0, PARENT_FILE,
                cost=0.001),
            _ev("su5", SUB_UUID_A, "2024-01-05T10:00:02+00:00", "user",      1, SUB_FILE_A),
            _ev("sa5", SUB_UUID_A, "2024-01-05T10:00:03+00:00", "assistant", 1, SUB_FILE_A,
                cost=0.002),
        ]
        _insert(events)
        rebuild_all()

        resp = client.get("/prompts/u5/fanout")
        assert resp.status_code == 200
        data = resp.json()
        levels = [w["level"] for w in data["warnings"]]
        assert "high" in levels

    def test_high_fanout_warning(self, client, test_db):
        # 6 subagents → fanout warning
        sub_uuids = [f"dd{i:06d}-0000-0000-0000-000000000000" for i in range(6)]
        sub_files  = [
            f"/home/user/.claude/projects/encoded/{PARENT_UUID}/subagents/agent-{i}.jsonl"
            for i in range(6)
        ]

        evs = [
            _ev("u6", PARENT_UUID, "2024-01-06T10:00:00+00:00", "user", 0, PARENT_FILE),
            _ev("a6", PARENT_UUID, "2024-01-06T10:00:01+00:00", "assistant", 0, PARENT_FILE,
                cost=0.001),
        ]
        for i, (sid, fp) in enumerate(zip(sub_uuids, sub_files)):
            evs.append(_ev(f"su6{i}", sid, f"2024-01-06T10:00:{2+i*2:02d}+00:00", "user",      1, fp))
            evs.append(_ev(f"sa6{i}", sid, f"2024-01-06T10:00:{3+i*2:02d}+00:00", "assistant", 1, fp, cost=0.0001))
        _insert(evs)
        rebuild_all()

        resp = client.get("/prompts/u6/fanout")
        assert resp.status_code == 200
        data = resp.json()
        assert data["fanout_count"] == 6
        warning_messages = " ".join(w["message"] for w in data["warnings"])
        assert "fan-out" in warning_messages.lower() or "fanout" in warning_messages.lower() or "subagent" in warning_messages.lower()

    def test_404_for_unknown_prompt(self, client, test_db):
        resp = client.get("/prompts/nonexistent-uuid/fanout")
        assert resp.status_code == 404
