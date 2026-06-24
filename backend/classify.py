"""
C7 / CTA-018 — Deterministic task-type classifier.

Classifies a session's task type from:
  1. Git branch name prefix  (highest priority)
  2. Prompt text keywords    (fallback)
  3. Agent type hint         (Phase-5 signal; accepted but unused until extraction lands)

User overrides persist in the task_type_overrides table and always win.

Task type buckets (locked in consolidated-advisor-plan.md §1):
  planning, implementation, code_review, security_review, testing,
  documentation, release, debugging, automation, unknown
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional

TASK_TYPES: frozenset[str] = frozenset({
    "planning",
    "implementation",
    "code_review",
    "security_review",
    "testing",
    "documentation",
    "release",
    "debugging",
    "automation",
    "unknown",
})

# Branch name prefix (first segment before '/') → task type
_BRANCH_PREFIX_MAP: dict[str, str] = {
    "fix":      "debugging",
    "bug":      "debugging",
    "bugfix":   "debugging",
    "hotfix":   "debugging",
    "feat":     "implementation",
    "feature":  "implementation",
    "add":      "implementation",
    "impl":     "implementation",
    "refactor": "implementation",
    "perf":     "implementation",
    "docs":     "documentation",
    "doc":      "documentation",
    "test":     "testing",
    "tests":    "testing",
    "chore":    "automation",
    "ci":       "automation",
    "release":  "release",
    "sec":      "security_review",
    "security": "security_review",
    "plan":     "planning",
    "planning": "planning",
    "design":   "planning",
    "review":   "code_review",
    "pr":       "code_review",
}

# Keyword rules checked against lowercased prompt text (more-specific first)
_KEYWORD_RULES: list[tuple[str, str]] = [
    ("security audit",      "security_review"),
    ("vulnerability",       "security_review"),
    ("pentest",             "security_review"),
    ("security review",     "security_review"),
    ("code review",         "code_review"),
    ("pull request",        "code_review"),
    ("review the diff",     "code_review"),
    ("review the code",     "code_review"),
    ("plan for",            "planning"),
    ("plan the",            "planning"),
    ("architect",           "planning"),
    ("requirements",        "planning"),
    ("release notes",       "release"),
    ("changelog",           "release"),
    ("bump version",        "release"),
    ("write tests",         "testing"),
    ("add tests",           "testing"),
    ("unit test",           "testing"),
    ("test coverage",       "testing"),
    ("write docs",          "documentation"),
    ("update docs",         "documentation"),
    ("document ",           "documentation"),
    ("readme",              "documentation"),
    ("fix the bug",         "debugging"),
    ("debug ",              "debugging"),
    ("troubleshoot",        "debugging"),
    ("not working",         "debugging"),
    ("automate",            "automation"),
    ("ci pipeline",         "automation"),
    ("github actions",      "automation"),
    ("implement",           "implementation"),
    ("refactor",            "implementation"),
]

# Agent type (subagent_type) → task type; used as last heuristic when branch + keywords fail
_AGENT_TYPE_MAP: dict[str, str] = {
    "implementer":          "implementation",
    "debugger":             "debugging",
    "test-engineer":        "testing",
    "docs-maintainer":      "documentation",
    "tech-writer":          "documentation",
    "code-reviewer":        "code_review",
    "security-review":      "security_review",
    "security-architect":   "security_review",
    "requirements-analyst": "planning",
    "tech-lead":            "planning",
    "devops-engineer":      "automation",
}


# ---------------------------------------------------------------------------
# Pure classifier functions — no DB, no network
# ---------------------------------------------------------------------------

def classify_from_branch(branch: Optional[str]) -> str:
    """Classify from the first segment (prefix) of a git branch name."""
    if not branch:
        return "unknown"
    prefix = branch.split("/")[0].lower().strip()
    return _BRANCH_PREFIX_MAP.get(prefix, "unknown")


def classify_from_keywords(prompt_text: Optional[str]) -> str:
    """Classify from prompt text using keyword matching."""
    if not prompt_text:
        return "unknown"
    text = prompt_text.lower()
    for keyword, task_type in _KEYWORD_RULES:
        if keyword in text:
            return task_type
    return "unknown"


def classify_task_type(
    branch: Optional[str] = None,
    prompt_text: Optional[str] = None,
    agent_type: Optional[str] = None,
) -> str:
    """
    Classify the task type for a session.

    Priority (first non-unknown wins):
      1. Branch prefix heuristic
      2. Prompt keyword scan
      3. Agent type hint (Phase-5 signal)

    Returns a string from TASK_TYPES.
    """
    t = classify_from_branch(branch)
    if t != "unknown":
        return t

    t = classify_from_keywords(prompt_text)
    if t != "unknown":
        return t

    if agent_type:
        agent_lower = agent_type.lower()
        for key, task_type in _AGENT_TYPE_MAP.items():
            if key in agent_lower:
                return task_type

    return "unknown"


# ---------------------------------------------------------------------------
# DB helpers — task_type_overrides table
# ---------------------------------------------------------------------------

def get_task_override(conn: sqlite3.Connection, session_id: str) -> Optional[str]:
    """Return the user-set task_type override for a session, or None."""
    row = conn.execute(
        "SELECT task_type FROM task_type_overrides WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    return row["task_type"] if row else None


def set_task_override(conn: sqlite3.Connection, session_id: str, task_type: str) -> None:
    """Persist a user task_type override for a session (upsert). Caller commits."""
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO task_type_overrides (session_id, task_type, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
            task_type  = excluded.task_type,
            updated_at = excluded.updated_at
        """,
        (session_id, task_type, now),
    )


def delete_task_override(conn: sqlite3.Connection, session_id: str) -> bool:
    """Remove user task_type override for a session. Returns True if a row was deleted."""
    cursor = conn.execute(
        "DELETE FROM task_type_overrides WHERE session_id = ?",
        (session_id,),
    )
    return cursor.rowcount > 0


def classify_session(
    conn: sqlite3.Connection,
    session_id: str,
    branch: Optional[str] = None,
    prompt_text: Optional[str] = None,
    agent_type: Optional[str] = None,
) -> dict:
    """
    Classify a session's task type, respecting the user override.
    Override always wins. Returns dict with task_type + override_active flag.
    """
    override = get_task_override(conn, session_id)
    if override:
        return {"task_type": override, "override_active": True, "source": "user_override"}

    branch_type = classify_from_branch(branch)
    if branch_type != "unknown":
        return {"task_type": branch_type, "override_active": False, "source": "branch_prefix"}

    keyword_type = classify_from_keywords(prompt_text)
    if keyword_type != "unknown":
        return {"task_type": keyword_type, "override_active": False, "source": "prompt_keywords"}

    if agent_type:
        agent_lower = agent_type.lower()
        for key, task_type in _AGENT_TYPE_MAP.items():
            if key in agent_lower:
                return {"task_type": task_type, "override_active": False, "source": "agent_type"}

    return {"task_type": "unknown", "override_active": False, "source": "none"}


# ---------------------------------------------------------------------------
# Cost aggregation queries (C7 — used by API routes)
# ---------------------------------------------------------------------------

def get_cost_by_repo(conn: sqlite3.Connection, days: int = 7) -> list[dict]:
    """
    C7 — Cost by repo: ranked by notional cost DESC.
    Uses events.repo_name (populated in PR5).
    All notional values are estimates.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = conn.execute(
        """
        SELECT
            COALESCE(repo_name, '(unknown)') AS repo_name,
            COUNT(DISTINCT session_id)       AS session_count,
            COALESCE(SUM(notional_cost), 0)  AS total_cost,
            COALESCE(SUM(
                input_tokens + output_tokens +
                cache_read_input_tokens +
                cache_write_5m_tokens + cache_write_1h_tokens
            ), 0)                            AS total_tokens
        FROM events
        WHERE timestamp >= ?
        GROUP BY COALESCE(repo_name, '(unknown)')
        ORDER BY total_cost DESC
        """,
        (cutoff,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_cost_by_branch(conn: sqlite3.Connection, days: int = 7) -> list[dict]:
    """
    C7 — Cost by branch: ranked by notional cost DESC.
    Uses events.git_branch.
    All notional values are estimates.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = conn.execute(
        """
        SELECT
            COALESCE(git_branch, '(unknown)') AS git_branch,
            COUNT(DISTINCT session_id)         AS session_count,
            COALESCE(SUM(notional_cost), 0)    AS total_cost,
            COALESCE(SUM(
                input_tokens + output_tokens +
                cache_read_input_tokens +
                cache_write_5m_tokens + cache_write_1h_tokens
            ), 0)                              AS total_tokens
        FROM events
        WHERE timestamp >= ?
        GROUP BY COALESCE(git_branch, '(unknown)')
        ORDER BY total_cost DESC
        """,
        (cutoff,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_cost_by_task(conn: sqlite3.Connection, days: int = 7) -> list[dict]:
    """
    C7 — Cost by task type: ranked by notional cost DESC.

    Task type is determined per session via: user override > branch prefix > prompt keywords.
    Totals reconcile with the sum of all event costs in the same window.
    All notional values are estimates.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    # Load all overrides upfront (cheap single query)
    overrides: dict[str, str] = {
        row["session_id"]: row["task_type"]
        for row in conn.execute(
            "SELECT session_id, task_type FROM task_type_overrides"
        ).fetchall()
    }

    # Per-session: branch + cost in window from events
    session_rows = conn.execute(
        """
        SELECT
            session_id,
            git_branch,
            COALESCE(SUM(notional_cost), 0) AS total_cost,
            COALESCE(SUM(
                input_tokens + output_tokens +
                cache_read_input_tokens +
                cache_write_5m_tokens + cache_write_1h_tokens
            ), 0) AS total_tokens
        FROM events
        WHERE timestamp >= ?
        GROUP BY session_id, git_branch
        """,
        (cutoff,),
    ).fetchall()

    # First user prompt text per session (keyword fallback for branch=unknown)
    prompt_rows = conn.execute(
        """
        SELECT session_id, user_text
        FROM prompts
        WHERE timestamp >= ?
          AND user_text IS NOT NULL
          AND user_text != ''
        ORDER BY session_id, timestamp ASC
        """,
        (cutoff,),
    ).fetchall()
    first_prompt: dict[str, str] = {}
    for row in prompt_rows:
        sid = row["session_id"]
        if sid not in first_prompt:
            first_prompt[sid] = row["user_text"]

    # Aggregate by task type
    totals: dict[str, dict] = defaultdict(lambda: {
        "total_cost": 0.0,
        "total_tokens": 0,
        "session_count": 0,
    })

    for row in session_rows:
        sid = row["session_id"]
        branch = row["git_branch"]
        prompt_text = first_prompt.get(sid)

        if sid in overrides:
            task_type = overrides[sid]
        else:
            task_type = classify_task_type(branch=branch, prompt_text=prompt_text)

        totals[task_type]["total_cost"] += float(row["total_cost"] or 0)
        totals[task_type]["total_tokens"] += int(row["total_tokens"] or 0)
        totals[task_type]["session_count"] += 1

    result = [
        {"task_type": tt, **data}
        for tt, data in totals.items()
    ]
    result.sort(key=lambda x: x["total_cost"], reverse=True)
    return result
