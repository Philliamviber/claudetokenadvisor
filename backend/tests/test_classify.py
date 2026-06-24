"""
Tests for PR13: task-type classifier + cost by repo/branch/task (C7, CTA-018/019).

Acceptance:
- Classifier matches labeled fixture set within tolerance.
- User override persists and wins over all heuristics.
- Cost by repo/branch/task renders and sorts; totals reconcile with event sums.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from backend.classify import (
    TASK_TYPES,
    _AGENT_TYPE_MAP,
    _BRANCH_PREFIX_MAP,
    classify_from_branch,
    classify_from_keywords,
    classify_session,
    classify_task_type,
    delete_task_override,
    get_cost_by_branch,
    get_cost_by_repo,
    get_cost_by_task,
    get_task_override,
    set_task_override,
)

# ---------------------------------------------------------------------------
# Labeled fixture set — all must classify correctly
# ---------------------------------------------------------------------------

LABELED_FIXTURES: list[tuple] = [
    # (branch, prompt_text, agent_type, expected_task_type)
    # Branch prefix wins
    ("fix/bug-123",        None,                                  None, "debugging"),
    ("bug/login-error",    None,                                  None, "debugging"),
    ("bugfix/crash",       None,                                  None, "debugging"),
    ("hotfix/prod",        None,                                  None, "debugging"),
    ("feat/new-feature",   None,                                  None, "implementation"),
    ("feature/auth",       None,                                  None, "implementation"),
    ("add/settings",       None,                                  None, "implementation"),
    ("impl/api",           None,                                  None, "implementation"),
    ("refactor/db",        None,                                  None, "implementation"),
    ("perf/optimize",      None,                                  None, "implementation"),
    ("docs/readme",        None,                                  None, "documentation"),
    ("doc/api-guide",      None,                                  None, "documentation"),
    ("test/coverage",      None,                                  None, "testing"),
    ("tests/unit",         None,                                  None, "testing"),
    ("chore/cleanup",      None,                                  None, "automation"),
    ("ci/pipeline",        None,                                  None, "automation"),
    ("release/v2.0",       None,                                  None, "release"),
    ("sec/audit",          None,                                  None, "security_review"),
    ("security/scan",      None,                                  None, "security_review"),
    ("plan/q3-goals",      None,                                  None, "planning"),
    ("planning/roadmap",   None,                                  None, "planning"),
    ("design/arch",        None,                                  None, "planning"),
    ("review/pr-123",      None,                                  None, "code_review"),
    # Branch takes priority over keywords
    ("fix/issue",          "Please implement the new feature",    None, "debugging"),
    ("feat/new",           "Write tests for everything",          None, "implementation"),
    ("docs/update",        "Fix the critical bug",                None, "documentation"),
    # Keyword fallback (branch unknown / absent)
    (None,                 "Security review of the API",          None, "security_review"),
    (None,                 "There is a vulnerability in login",   None, "security_review"),
    (None,                 "Please implement authentication",     None, "implementation"),
    (None,                 "Refactor the data layer",             None, "implementation"),
    (None,                 "Write tests for the login function",  None, "testing"),
    (None,                 "Unit test the parser module",         None, "testing"),
    (None,                 "Update docs for the new API",         None, "documentation"),
    (None,                 "Write docs for onboarding",           None, "documentation"),
    (None,                 "Fix the bug where login fails",       None, "debugging"),
    (None,                 "Debug the authentication error",      None, "debugging"),
    (None,                 "Automate the release process",        None, "automation"),
    (None,                 "Create a CI pipeline for this repo",  None, "automation"),
    (None,                 "Write release notes for v1.2",        None, "release"),
    (None,                 "Plan the new architecture",           None, "planning"),
    (None,                 "Define requirements for the feature", None, "planning"),
    (None,                 "Code review the PR changes",          None, "code_review"),
    # Agent type fallback (branch + prompt both absent)
    (None,                 None,                                  "implementer",          "implementation"),
    (None,                 None,                                  "debugger",             "debugging"),
    (None,                 None,                                  "test-engineer",        "testing"),
    (None,                 None,                                  "docs-maintainer",      "documentation"),
    (None,                 None,                                  "tech-writer",          "documentation"),
    (None,                 None,                                  "code-reviewer",        "code_review"),
    (None,                 None,                                  "security-architect",   "security_review"),
    (None,                 None,                                  "requirements-analyst", "planning"),
    (None,                 None,                                  "devops-engineer",      "automation"),
    # Unknown when nothing matches
    (None,                 None,                                  None,                   "unknown"),
    ("main",               None,                                  None,                   "unknown"),
    ("master",             None,                                  None,                   "unknown"),
    ("advisor-v2",         None,                                  None,                   "unknown"),
]


class TestLabeledFixtures:
    """All fixtures in LABELED_FIXTURES must classify correctly."""

    @pytest.mark.parametrize("branch,prompt_text,agent_type,expected", LABELED_FIXTURES)
    def test_classify_task_type(self, branch, prompt_text, agent_type, expected):
        result = classify_task_type(
            branch=branch, prompt_text=prompt_text, agent_type=agent_type
        )
        assert result == expected, (
            f"classify_task_type(branch={branch!r}, prompt_text={prompt_text!r}, "
            f"agent_type={agent_type!r}) → {result!r}, want {expected!r}"
        )

    def test_accuracy_100_percent(self):
        """Convenience: assert all fixtures pass (tolerance = 0 errors)."""
        errors = []
        for branch, prompt_text, agent_type, expected in LABELED_FIXTURES:
            result = classify_task_type(
                branch=branch, prompt_text=prompt_text, agent_type=agent_type
            )
            if result != expected:
                pt_short = (prompt_text[:40] if prompt_text else None)
                errors.append(
                    f"  branch={branch!r} prompt={pt_short!r}"
                    f" agent={agent_type!r} -> {result!r} (want {expected!r})"
                )
        assert not errors, "Classifier mismatches:\n" + "\n".join(errors)


# ---------------------------------------------------------------------------
# TestClassifyFromBranch
# ---------------------------------------------------------------------------

class TestClassifyFromBranch:
    def test_all_mapped_prefixes_covered(self):
        for prefix, expected in _BRANCH_PREFIX_MAP.items():
            result = classify_from_branch(f"{prefix}/some-topic")
            assert result == expected, f"prefix={prefix!r} → {result!r} want {expected!r}"

    def test_prefix_is_case_insensitive(self):
        assert classify_from_branch("FIX/bug") == "debugging"
        assert classify_from_branch("FEAT/new") == "implementation"

    def test_branch_without_slash_uses_whole_name(self):
        # "fix" without a slash should map to debugging
        assert classify_from_branch("fix") == "debugging"

    def test_none_returns_unknown(self):
        assert classify_from_branch(None) == "unknown"

    def test_empty_string_returns_unknown(self):
        assert classify_from_branch("") == "unknown"

    def test_unrecognised_prefix_returns_unknown(self):
        assert classify_from_branch("main") == "unknown"
        assert classify_from_branch("master") == "unknown"
        assert classify_from_branch("wip/something") == "unknown"

    def test_deep_path_uses_first_segment_only(self):
        # fix/jira/CTA-123 → prefix is "fix"
        assert classify_from_branch("fix/jira/CTA-123") == "debugging"
        assert classify_from_branch("feat/team/add-feature") == "implementation"


# ---------------------------------------------------------------------------
# TestClassifyFromKeywords
# ---------------------------------------------------------------------------

class TestClassifyFromKeywords:
    def test_none_returns_unknown(self):
        assert classify_from_keywords(None) == "unknown"

    def test_empty_returns_unknown(self):
        assert classify_from_keywords("") == "unknown"

    def test_no_match_returns_unknown(self):
        assert classify_from_keywords("hello world") == "unknown"

    def test_case_insensitive(self):
        assert classify_from_keywords("IMPLEMENT the module") == "implementation"
        assert classify_from_keywords("Security Audit") == "security_review"

    def test_more_specific_rules_take_priority(self):
        # "security review" should beat generic "review the code"
        result = classify_from_keywords("please do a security review of the code")
        assert result == "security_review"

    def test_security_audit_detected(self):
        assert classify_from_keywords("run a security audit") == "security_review"

    def test_vulnerability_detected(self):
        assert classify_from_keywords("there is a vulnerability in this code") == "security_review"

    def test_implement_detected(self):
        assert classify_from_keywords("can you implement the auth module") == "implementation"

    def test_unit_test_detected(self):
        assert classify_from_keywords("add unit test coverage for parser") == "testing"

    def test_readme_detected(self):
        assert classify_from_keywords("update the readme file") == "documentation"

    def test_changelog_detected(self):
        assert classify_from_keywords("write a changelog for this release") == "release"

    def test_architect_detected(self):
        assert classify_from_keywords("can you architect the new system") == "planning"

    def test_ci_pipeline_detected(self):
        assert classify_from_keywords("set up a ci pipeline for the project") == "automation"


# ---------------------------------------------------------------------------
# TestClassifyTaskTypePriority
# ---------------------------------------------------------------------------

class TestClassifyTaskTypePriority:
    def test_branch_wins_over_keywords(self):
        # branch says debugging; prompt says implementation
        result = classify_task_type(branch="fix/bug", prompt_text="implement the feature")
        assert result == "debugging"

    def test_branch_wins_over_agent_type(self):
        result = classify_task_type(branch="docs/readme", agent_type="implementer")
        assert result == "documentation"

    def test_keywords_win_over_agent_type(self):
        # branch unknown → fall through to keywords → before agent_type
        result = classify_task_type(branch=None, prompt_text="write tests for login", agent_type="implementer")
        assert result == "testing"

    def test_agent_type_used_when_branch_and_keywords_fail(self):
        result = classify_task_type(branch=None, prompt_text="hello", agent_type="debugger")
        assert result == "debugging"

    def test_all_none_returns_unknown(self):
        result = classify_task_type()
        assert result == "unknown"

    def test_result_always_in_task_types(self):
        for branch, prompt_text, agent_type, _ in LABELED_FIXTURES:
            result = classify_task_type(branch=branch, prompt_text=prompt_text, agent_type=agent_type)
            assert result in TASK_TYPES


# ---------------------------------------------------------------------------
# In-memory DB helpers
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid                     TEXT NOT NULL UNIQUE,
    session_id               TEXT NOT NULL,
    timestamp                TEXT NOT NULL,
    event_type               TEXT NOT NULL DEFAULT 'assistant',
    git_branch               TEXT,
    repo_name                TEXT,
    notional_cost            REAL,
    input_tokens             INTEGER DEFAULT 0,
    output_tokens            INTEGER DEFAULT 0,
    cache_read_input_tokens  INTEGER DEFAULT 0,
    cache_write_5m_tokens    INTEGER DEFAULT 0,
    cache_write_1h_tokens    INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sessions (
    session_id  TEXT PRIMARY KEY,
    git_branch  TEXT,
    cwd         TEXT
);
CREATE TABLE IF NOT EXISTS prompts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_uuid TEXT NOT NULL UNIQUE,
    session_id  TEXT NOT NULL,
    timestamp   TEXT NOT NULL,
    user_text   TEXT
);
CREATE TABLE IF NOT EXISTS task_type_overrides (
    session_id  TEXT PRIMARY KEY,
    task_type   TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
"""


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    conn.commit()
    return conn


def _now_minus(hours: int = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def _insert_event(
    conn, uuid, session_id, timestamp,
    notional_cost=0.0,
    repo_name=None,
    git_branch=None,
    input_tokens=0,
    output_tokens=0,
):
    conn.execute(
        """INSERT INTO events
           (uuid, session_id, timestamp, notional_cost, repo_name, git_branch,
            input_tokens, output_tokens)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (uuid, session_id, timestamp, notional_cost, repo_name, git_branch,
         input_tokens, output_tokens),
    )


def _insert_session(conn, session_id, git_branch=None):
    conn.execute(
        "INSERT OR IGNORE INTO sessions (session_id, git_branch) VALUES (?, ?)",
        (session_id, git_branch),
    )


def _insert_prompt(conn, prompt_uuid, session_id, timestamp, user_text=None):
    conn.execute(
        "INSERT INTO prompts (prompt_uuid, session_id, timestamp, user_text) VALUES (?, ?, ?, ?)",
        (prompt_uuid, session_id, timestamp, user_text),
    )


# ---------------------------------------------------------------------------
# TestTaskOverridePersistence
# ---------------------------------------------------------------------------

class TestTaskOverridePersistence:
    def test_get_override_returns_none_when_absent(self):
        conn = _make_conn()
        assert get_task_override(conn, "sess-1") is None

    def test_set_and_get_override(self):
        conn = _make_conn()
        set_task_override(conn, "sess-1", "testing")
        conn.commit()
        assert get_task_override(conn, "sess-1") == "testing"

    def test_override_upserts_on_second_set(self):
        conn = _make_conn()
        set_task_override(conn, "sess-1", "testing")
        set_task_override(conn, "sess-1", "debugging")
        conn.commit()
        assert get_task_override(conn, "sess-1") == "debugging"

    def test_delete_override(self):
        conn = _make_conn()
        set_task_override(conn, "sess-1", "testing")
        conn.commit()
        deleted = delete_task_override(conn, "sess-1")
        conn.commit()
        assert deleted is True
        assert get_task_override(conn, "sess-1") is None

    def test_delete_nonexistent_returns_false(self):
        conn = _make_conn()
        assert delete_task_override(conn, "nonexistent") is False

    def test_multiple_sessions_isolated(self):
        conn = _make_conn()
        set_task_override(conn, "sess-A", "implementation")
        set_task_override(conn, "sess-B", "testing")
        conn.commit()
        assert get_task_override(conn, "sess-A") == "implementation"
        assert get_task_override(conn, "sess-B") == "testing"
        assert get_task_override(conn, "sess-C") is None

    def test_override_must_be_valid_task_type(self):
        """Override storage doesn't validate — validation is at the API layer."""
        conn = _make_conn()
        # The DB helper accepts any string; validation is in the API validator
        set_task_override(conn, "sess-1", "any_string")
        conn.commit()
        assert get_task_override(conn, "sess-1") == "any_string"


# ---------------------------------------------------------------------------
# TestClassifySession — override always wins
# ---------------------------------------------------------------------------

class TestClassifySession:
    def test_override_wins_over_branch(self):
        conn = _make_conn()
        set_task_override(conn, "sess-1", "testing")
        conn.commit()
        result = classify_session(conn, "sess-1", branch="fix/bug")
        assert result["task_type"] == "testing"
        assert result["override_active"] is True
        assert result["source"] == "user_override"

    def test_override_wins_over_keywords(self):
        conn = _make_conn()
        set_task_override(conn, "sess-1", "release")
        conn.commit()
        result = classify_session(
            conn, "sess-1",
            branch=None,
            prompt_text="implement the entire feature",
        )
        assert result["task_type"] == "release"
        assert result["override_active"] is True

    def test_branch_used_when_no_override(self):
        conn = _make_conn()
        result = classify_session(conn, "sess-1", branch="feat/new-module")
        assert result["task_type"] == "implementation"
        assert result["override_active"] is False
        assert result["source"] == "branch_prefix"

    def test_keyword_used_when_branch_unknown(self):
        conn = _make_conn()
        result = classify_session(
            conn, "sess-1", branch="main", prompt_text="write tests for the parser"
        )
        assert result["task_type"] == "testing"
        assert result["override_active"] is False
        assert result["source"] == "prompt_keywords"

    def test_unknown_when_nothing_matches(self):
        conn = _make_conn()
        result = classify_session(conn, "sess-1")
        assert result["task_type"] == "unknown"
        assert result["override_active"] is False


# ---------------------------------------------------------------------------
# TestGetCostByRepo
# ---------------------------------------------------------------------------

class TestGetCostByRepo:
    def test_no_events_returns_empty(self):
        conn = _make_conn()
        assert get_cost_by_repo(conn, days=7) == []

    def test_single_repo(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=1.0, repo_name="myrepo")
        _insert_event(conn, "e2", "s1", ts, notional_cost=0.5, repo_name="myrepo")
        conn.commit()
        rows = get_cost_by_repo(conn, days=7)
        assert len(rows) == 1
        assert rows[0]["repo_name"] == "myrepo"
        assert rows[0]["total_cost"] == pytest.approx(1.5, abs=1e-6)
        assert rows[0]["session_count"] == 1

    def test_multiple_repos_sorted_desc(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=3.0, repo_name="cheaprepo")
        _insert_event(conn, "e2", "s2", ts, notional_cost=10.0, repo_name="expensiverepo")
        conn.commit()
        rows = get_cost_by_repo(conn, days=7)
        assert rows[0]["repo_name"] == "expensiverepo"
        assert rows[1]["repo_name"] == "cheaprepo"

    def test_events_outside_window_excluded(self):
        conn = _make_conn()
        recent = _now_minus(1)
        old = _now_minus(24 * 10)  # 10 days ago
        _insert_event(conn, "e1", "s1", recent, notional_cost=2.0, repo_name="repo1")
        _insert_event(conn, "e2", "s2", old, notional_cost=99.0, repo_name="repo1")
        conn.commit()
        rows = get_cost_by_repo(conn, days=7)
        assert len(rows) == 1
        assert rows[0]["total_cost"] == pytest.approx(2.0, abs=1e-6)

    def test_null_repo_grouped_as_unknown(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=1.0, repo_name=None)
        conn.commit()
        rows = get_cost_by_repo(conn, days=7)
        assert len(rows) == 1
        assert rows[0]["repo_name"] == "(unknown)"

    def test_total_reconciles_with_event_sum(self):
        conn = _make_conn()
        ts = _now_minus(1)
        costs = [1.25, 2.50, 0.75, 3.00]
        repos = ["repo1", "repo2", "repo1", "repo3"]
        for i, (cost, repo) in enumerate(zip(costs, repos)):
            _insert_event(conn, f"e{i}", f"s{i}", ts, notional_cost=cost, repo_name=repo)
        conn.commit()
        rows = get_cost_by_repo(conn, days=7)
        total_from_rows = sum(r["total_cost"] for r in rows)
        assert total_from_rows == pytest.approx(sum(costs), abs=1e-6)


# ---------------------------------------------------------------------------
# TestGetCostByBranch
# ---------------------------------------------------------------------------

class TestGetCostByBranch:
    def test_no_events_returns_empty(self):
        conn = _make_conn()
        assert get_cost_by_branch(conn, days=7) == []

    def test_single_branch(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=2.0, git_branch="feat/auth")
        _insert_event(conn, "e2", "s1", ts, notional_cost=1.0, git_branch="feat/auth")
        conn.commit()
        rows = get_cost_by_branch(conn, days=7)
        assert len(rows) == 1
        assert rows[0]["git_branch"] == "feat/auth"
        assert rows[0]["total_cost"] == pytest.approx(3.0, abs=1e-6)

    def test_sorted_desc(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=5.0, git_branch="fix/bug")
        _insert_event(conn, "e2", "s2", ts, notional_cost=1.0, git_branch="docs/readme")
        conn.commit()
        rows = get_cost_by_branch(conn, days=7)
        assert rows[0]["git_branch"] == "fix/bug"
        assert rows[1]["git_branch"] == "docs/readme"

    def test_null_branch_grouped_as_unknown(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=1.5, git_branch=None)
        conn.commit()
        rows = get_cost_by_branch(conn, days=7)
        assert rows[0]["git_branch"] == "(unknown)"

    def test_total_reconciles(self):
        conn = _make_conn()
        ts = _now_minus(1)
        costs = [1.0, 2.0, 3.0]
        branches = ["fix/a", "feat/b", "fix/a"]
        for i, (cost, branch) in enumerate(zip(costs, branches)):
            _insert_event(conn, f"e{i}", f"s{i}", ts, notional_cost=cost, git_branch=branch)
        conn.commit()
        rows = get_cost_by_branch(conn, days=7)
        total_from_rows = sum(r["total_cost"] for r in rows)
        assert total_from_rows == pytest.approx(sum(costs), abs=1e-6)


# ---------------------------------------------------------------------------
# TestGetCostByTask
# ---------------------------------------------------------------------------

class TestGetCostByTask:
    def test_no_events_returns_empty(self):
        conn = _make_conn()
        assert get_cost_by_task(conn, days=7) == []

    def test_branch_classification(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=2.0, git_branch="feat/auth")
        _insert_event(conn, "e2", "s1", ts, notional_cost=1.0, git_branch="feat/auth")
        conn.commit()
        rows = get_cost_by_task(conn, days=7)
        task_map = {r["task_type"]: r for r in rows}
        assert "implementation" in task_map
        assert task_map["implementation"]["total_cost"] == pytest.approx(3.0, abs=1e-6)
        assert task_map["implementation"]["session_count"] == 1

    def test_multiple_task_types_sorted_desc(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=10.0, git_branch="feat/big")
        _insert_event(conn, "e2", "s2", ts, notional_cost=1.0, git_branch="docs/readme")
        conn.commit()
        rows = get_cost_by_task(conn, days=7)
        assert rows[0]["task_type"] == "implementation"
        assert rows[1]["task_type"] == "documentation"

    def test_override_wins_over_branch(self):
        conn = _make_conn()
        ts = _now_minus(1)
        # Session s1 has feat/ branch (→ implementation) but override → testing
        _insert_event(conn, "e1", "s1", ts, notional_cost=5.0, git_branch="feat/auth")
        set_task_override(conn, "s1", "testing")
        conn.commit()
        rows = get_cost_by_task(conn, days=7)
        task_map = {r["task_type"]: r for r in rows}
        assert "testing" in task_map
        assert task_map["testing"]["total_cost"] == pytest.approx(5.0, abs=1e-6)
        assert "implementation" not in task_map

    def test_override_wins_over_keywords(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=3.0, git_branch=None)
        _insert_session(conn, "s1")
        _insert_prompt(conn, "p1", "s1", ts, user_text="implement the auth module")
        set_task_override(conn, "s1", "release")
        conn.commit()
        rows = get_cost_by_task(conn, days=7)
        task_map = {r["task_type"]: r for r in rows}
        assert "release" in task_map
        assert "implementation" not in task_map

    def test_keyword_fallback_for_unknown_branch(self):
        conn = _make_conn()
        ts = _now_minus(1)
        _insert_event(conn, "e1", "s1", ts, notional_cost=2.0, git_branch=None)
        _insert_prompt(conn, "p1", "s1", ts, user_text="write tests for the auth module")
        conn.commit()
        rows = get_cost_by_task(conn, days=7)
        task_map = {r["task_type"]: r for r in rows}
        assert "testing" in task_map

    def test_events_outside_window_excluded(self):
        conn = _make_conn()
        recent = _now_minus(1)
        old = _now_minus(24 * 10)
        _insert_event(conn, "e1", "s1", recent, notional_cost=2.0, git_branch="fix/bug")
        _insert_event(conn, "e2", "s2", old, notional_cost=99.0, git_branch="fix/bug")
        conn.commit()
        rows = get_cost_by_task(conn, days=7)
        task_map = {r["task_type"]: r for r in rows}
        assert task_map["debugging"]["total_cost"] == pytest.approx(2.0, abs=1e-6)

    def test_total_reconciles_with_event_sum(self):
        conn = _make_conn()
        ts = _now_minus(1)
        costs = [1.5, 2.5, 0.5, 3.0]
        branches = ["fix/a", "feat/b", "docs/readme", "test/cov"]
        for i, (cost, branch) in enumerate(zip(costs, branches)):
            _insert_event(conn, f"e{i}", f"s{i}", ts, notional_cost=cost, git_branch=branch)
        conn.commit()
        rows = get_cost_by_task(conn, days=7)
        total_from_rows = sum(r["total_cost"] for r in rows)
        assert total_from_rows == pytest.approx(sum(costs), abs=1e-6)

    def test_session_count_correct(self):
        conn = _make_conn()
        ts = _now_minus(1)
        # Two sessions both on feat/ branch
        _insert_event(conn, "e1", "s1", ts, notional_cost=1.0, git_branch="feat/a")
        _insert_event(conn, "e2", "s2", ts, notional_cost=2.0, git_branch="feat/b")
        conn.commit()
        rows = get_cost_by_task(conn, days=7)
        task_map = {r["task_type"]: r for r in rows}
        assert task_map["implementation"]["session_count"] == 2


# ---------------------------------------------------------------------------
# TestTaskTypesConstant
# ---------------------------------------------------------------------------

class TestTaskTypesConstant:
    def test_all_expected_types_present(self):
        expected = {
            "planning", "implementation", "code_review", "security_review",
            "testing", "documentation", "release", "debugging", "automation",
            "unknown",
        }
        assert TASK_TYPES == expected

    def test_result_always_in_task_types(self):
        for branch, prompt_text, agent_type, _ in LABELED_FIXTURES:
            result = classify_task_type(branch=branch, prompt_text=prompt_text, agent_type=agent_type)
            assert result in TASK_TYPES


# ---------------------------------------------------------------------------
# TestClassifyNoNetworkCalls
# ---------------------------------------------------------------------------

class TestClassifyNoNetworkCalls:
    def test_classify_imports_no_network_libraries(self):
        import pathlib
        import backend.classify as mod
        source = pathlib.Path(mod.__file__).read_text(encoding="utf-8")
        network_libs = ["anthropic", "requests", "httpx", "urllib3", "aiohttp", "http.client"]
        for lib in network_libs:
            assert lib not in source, (
                f"classify.py must not import {lib!r} — no network calls allowed"
            )
