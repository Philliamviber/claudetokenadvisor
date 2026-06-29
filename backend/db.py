"""
SQLite schema + idempotent upsert functions.
All upserts are keyed on uuid/requestId so re-ingest never double-counts.
"""
import sqlite3
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from .config import DB_PATH

logger = logging.getLogger(__name__)

DDL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uuid          TEXT NOT NULL UNIQUE,
    request_id    TEXT,
    session_id    TEXT NOT NULL,
    file_path     TEXT NOT NULL,
    event_type    TEXT NOT NULL,        -- 'user' | 'assistant' | 'system' | 'summary'
    timestamp     TEXT NOT NULL,
    model         TEXT,
    is_sidechain  INTEGER NOT NULL DEFAULT 0,
    cwd           TEXT,
    git_branch    TEXT,
    version       TEXT,
    entrypoint    TEXT,
    user_type     TEXT,
    parent_uuid   TEXT,
    -- token counts
    input_tokens           INTEGER DEFAULT 0,
    output_tokens          INTEGER DEFAULT 0,
    cache_read_input_tokens INTEGER DEFAULT 0,
    cache_write_5m_tokens  INTEGER DEFAULT 0,
    cache_write_1h_tokens  INTEGER DEFAULT 0,
    -- computed notional cost (USD, nullable when model unknown)
    notional_cost REAL,
    -- derived fields (PR5)
    repo_name               TEXT,    -- last segment of cwd (nullable)
    context_tokens_estimate INTEGER, -- input + cache_read + cache_creation (assistant turns only)
    -- raw user content text (truncated at 10000 chars for privacy)
    user_text     TEXT,
    -- full raw JSON blob (for drill-down)
    raw_json      TEXT
);

CREATE INDEX IF NOT EXISTS idx_events_session   ON events(session_id);
CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events(timestamp);
CREATE INDEX IF NOT EXISTS idx_events_type      ON events(event_type);
CREATE INDEX IF NOT EXISTS idx_events_sidechain ON events(is_sidechain);

CREATE TABLE IF NOT EXISTS prompts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_uuid     TEXT NOT NULL UNIQUE,  -- uuid of the triggering user event
    session_id      TEXT NOT NULL,
    window_id       TEXT,                  -- FK to windows.window_id
    timestamp       TEXT NOT NULL,
    model           TEXT,
    -- aggregated token counts across all assistant turns in this prompt
    total_input_tokens           INTEGER DEFAULT 0,
    total_output_tokens          INTEGER DEFAULT 0,
    total_cache_read_tokens      INTEGER DEFAULT 0,
    total_cache_write_5m_tokens  INTEGER DEFAULT 0,
    total_cache_write_1h_tokens  INTEGER DEFAULT 0,
    -- subagent subtotals
    subagent_input_tokens        INTEGER DEFAULT 0,
    subagent_output_tokens       INTEGER DEFAULT 0,
    -- subagent fan-out (PR4)
    has_subagents                INTEGER DEFAULT 0,
    subagent_fanout              INTEGER DEFAULT 0,
    notional_cost                REAL,
    user_text                    TEXT,
    review_id                    INTEGER   -- FK to reviews
);

CREATE INDEX IF NOT EXISTS idx_prompts_session  ON prompts(session_id);
CREATE INDEX IF NOT EXISTS idx_prompts_window   ON prompts(window_id);
CREATE INDEX IF NOT EXISTS idx_prompts_ts       ON prompts(timestamp);

CREATE TABLE IF NOT EXISTS sessions (
    session_id   TEXT PRIMARY KEY,
    file_path    TEXT NOT NULL,
    cwd          TEXT,
    git_branch   TEXT,
    start_time   TEXT,
    end_time     TEXT,
    event_count  INTEGER DEFAULT 0,
    total_input_tokens          INTEGER DEFAULT 0,
    total_output_tokens         INTEGER DEFAULT 0,
    total_cache_read_tokens     INTEGER DEFAULT 0,
    total_cache_write_5m_tokens INTEGER DEFAULT 0,
    total_cache_write_1h_tokens INTEGER DEFAULT 0,
    notional_cost               REAL
);

CREATE TABLE IF NOT EXISTS windows (
    window_id    TEXT PRIMARY KEY,   -- ISO start timestamp
    start_time   TEXT NOT NULL,
    end_time     TEXT,
    total_input_tokens          INTEGER DEFAULT 0,
    total_output_tokens         INTEGER DEFAULT 0,
    total_cache_read_tokens     INTEGER DEFAULT 0,
    total_cache_write_5m_tokens INTEGER DEFAULT 0,
    total_cache_write_1h_tokens INTEGER DEFAULT 0,
    notional_cost               REAL,
    prompt_count INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS reviews (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_uuid     TEXT NOT NULL UNIQUE,
    model_used      TEXT,
    score           INTEGER,
    verdict         TEXT,
    cost_efficiency TEXT,
    issues          TEXT,   -- JSON array
    rewrite_suggestions TEXT, -- JSON array
    claude_code_tips    TEXT, -- JSON array
    syntax_hints        TEXT, -- JSON array
    created_at      TEXT,
    raw_response    TEXT
);

CREATE TABLE IF NOT EXISTS ingest_state (
    file_path   TEXT PRIMARY KEY,
    last_offset INTEGER NOT NULL DEFAULT 0,
    last_mtime  REAL
);

CREATE TABLE IF NOT EXISTS recommendations (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id        TEXT,
    created_at        TEXT NOT NULL,
    severity          TEXT NOT NULL,   -- 'info' | 'warning' | 'critical'
    type              TEXT NOT NULL,   -- rule identifier e.g. 'context_approaching_limit'
    message           TEXT NOT NULL,
    reason            TEXT,
    evidence          TEXT,            -- JSON string
    suggested_action  TEXT,
    estimated_benefit TEXT,
    acknowledged      INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_recs_session  ON recommendations(session_id);
CREATE INDEX IF NOT EXISTS idx_recs_severity ON recommendations(severity);
CREATE INDEX IF NOT EXISTS idx_recs_ack      ON recommendations(acknowledged);

CREATE TABLE IF NOT EXISTS budget_rules (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_type  TEXT NOT NULL,   -- 'session' | 'repo_daily' | 'repo_weekly' | 'automation_run'
    scope_value TEXT,            -- repo name or session_id; NULL means all
    cap_dollars REAL NOT NULL,
    label       TEXT,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_budget_scope ON budget_rules(scope_type, scope_value);

CREATE TABLE IF NOT EXISTS task_type_overrides (
    session_id  TEXT PRIMARY KEY,
    task_type   TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS command_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_uuid  TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    tool_use_id TEXT NOT NULL UNIQUE,
    tool_name   TEXT NOT NULL,
    command     TEXT,
    agent_name  TEXT,
    is_error    INTEGER NOT NULL DEFAULT 0,
    error_text  TEXT,
    error_sig   TEXT,
    timestamp   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cmdevt_session ON command_events(session_id);
CREATE INDEX IF NOT EXISTS idx_cmdevt_tool    ON command_events(tool_name);
CREATE INDEX IF NOT EXISTS idx_cmdevt_error   ON command_events(is_error);

CREATE TABLE IF NOT EXISTS artifacts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    event_uuid    TEXT NOT NULL,
    session_id    TEXT NOT NULL,
    tool_use_id   TEXT NOT NULL UNIQUE,
    artifact_type TEXT NOT NULL,
    file_path     TEXT NOT NULL,
    timestamp     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_artifacts_session ON artifacts(session_id);
CREATE INDEX IF NOT EXISTS idx_artifacts_type    ON artifacts(artifact_type);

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

CREATE INDEX IF NOT EXISTS idx_pr_runs_run     ON pr_runs(run_id);
CREATE INDEX IF NOT EXISTS idx_pr_runs_session ON pr_runs(session_id);

CREATE TABLE IF NOT EXISTS api_usage (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp            TEXT NOT NULL,
    model                TEXT NOT NULL,
    input_tokens         INTEGER NOT NULL DEFAULT 0,
    output_tokens        INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens    INTEGER NOT NULL DEFAULT 0,
    cache_creation_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd             REAL,
    source               TEXT NOT NULL DEFAULT 'review'
);

CREATE INDEX IF NOT EXISTS idx_api_usage_ts ON api_usage(timestamp);
"""


def _run_migrations(conn: sqlite3.Connection):
    """Additive schema migrations — safe to call on an existing DB."""
    prompts_cols = {row[1] for row in conn.execute("PRAGMA table_info(prompts)")}
    if "has_subagents" not in prompts_cols:
        conn.execute("ALTER TABLE prompts ADD COLUMN has_subagents INTEGER DEFAULT 0")
    if "subagent_fanout" not in prompts_cols:
        conn.execute("ALTER TABLE prompts ADD COLUMN subagent_fanout INTEGER DEFAULT 0")

    events_cols = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
    if "repo_name" not in events_cols:
        conn.execute("ALTER TABLE events ADD COLUMN repo_name TEXT")
    if "context_tokens_estimate" not in events_cols:
        conn.execute("ALTER TABLE events ADD COLUMN context_tokens_estimate INTEGER")

    # PR0: ensure unique constraint for pr_runs(run_id, pr_number) via index
    existing_indexes = {row[1] for row in conn.execute("SELECT * FROM sqlite_master WHERE type='index'")}
    if "idx_pr_runs_unique" not in existing_indexes:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_pr_runs_unique ON pr_runs(run_id, pr_number)"
        )

    # PR1: lifecycle flag for zero-token sessions
    sessions_cols = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
    if "is_lifecycle" not in sessions_cols:
        conn.execute("ALTER TABLE sessions ADD COLUMN is_lifecycle INTEGER DEFAULT 0")

    # PR5: quality scan summary (JSON) on prompts
    prompts_cols2 = {row[1] for row in conn.execute("PRAGMA table_info(prompts)")}
    if "quality" not in prompts_cols2:
        conn.execute("ALTER TABLE prompts ADD COLUMN quality TEXT")

    # PR13: api_usage table (additive — DDL covers new DBs; migration covers existing)
    existing_tables = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    if "api_usage" not in existing_tables:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS api_usage (
                id                   INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp            TEXT NOT NULL,
                model                TEXT NOT NULL,
                input_tokens         INTEGER NOT NULL DEFAULT 0,
                output_tokens        INTEGER NOT NULL DEFAULT 0,
                cache_read_tokens    INTEGER NOT NULL DEFAULT 0,
                cache_creation_tokens INTEGER NOT NULL DEFAULT 0,
                cost_usd             REAL,
                source               TEXT NOT NULL DEFAULT 'review'
            );
            CREATE INDEX IF NOT EXISTS idx_api_usage_ts ON api_usage(timestamp);
        """)

    conn.commit()


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    try:
        conn.executescript(DDL)
        conn.commit()
        _run_migrations(conn)
        logger.info("Database initialized at %s", DB_PATH)
    finally:
        conn.close()


def upsert_event(conn: sqlite3.Connection, event: dict):
    """Idempotent insert-or-replace for a parsed event."""
    row = {
        "repo_name": None,
        "context_tokens_estimate": None,
        **event,
    }
    conn.execute(
        """
        INSERT INTO events (
            uuid, request_id, session_id, file_path, event_type, timestamp,
            model, is_sidechain, cwd, git_branch, version, entrypoint, user_type, parent_uuid,
            input_tokens, output_tokens, cache_read_input_tokens,
            cache_write_5m_tokens, cache_write_1h_tokens,
            notional_cost, repo_name, context_tokens_estimate,
            user_text, raw_json
        ) VALUES (
            :uuid, :request_id, :session_id, :file_path, :event_type, :timestamp,
            :model, :is_sidechain, :cwd, :git_branch, :version, :entrypoint, :user_type, :parent_uuid,
            :input_tokens, :output_tokens, :cache_read_input_tokens,
            :cache_write_5m_tokens, :cache_write_1h_tokens,
            :notional_cost, :repo_name, :context_tokens_estimate,
            :user_text, :raw_json
        )
        ON CONFLICT(uuid) DO UPDATE SET
            request_id = excluded.request_id,
            session_id = excluded.session_id,
            file_path = excluded.file_path,
            event_type = excluded.event_type,
            timestamp = excluded.timestamp,
            model = excluded.model,
            is_sidechain = excluded.is_sidechain,
            cwd = excluded.cwd,
            git_branch = excluded.git_branch,
            version = excluded.version,
            entrypoint = excluded.entrypoint,
            user_type = excluded.user_type,
            parent_uuid = excluded.parent_uuid,
            input_tokens = excluded.input_tokens,
            output_tokens = excluded.output_tokens,
            cache_read_input_tokens = excluded.cache_read_input_tokens,
            cache_write_5m_tokens = excluded.cache_write_5m_tokens,
            cache_write_1h_tokens = excluded.cache_write_1h_tokens,
            notional_cost = excluded.notional_cost,
            repo_name = excluded.repo_name,
            context_tokens_estimate = excluded.context_tokens_estimate,
            user_text = excluded.user_text,
            raw_json = excluded.raw_json
        """,
        row,
    )


def upsert_session(conn: sqlite3.Connection, session: dict):
    row = {"is_lifecycle": 0, **session}
    conn.execute(
        """
        INSERT INTO sessions (
            session_id, file_path, cwd, git_branch, start_time, end_time,
            event_count, total_input_tokens, total_output_tokens,
            total_cache_read_tokens, total_cache_write_5m_tokens, total_cache_write_1h_tokens,
            notional_cost, is_lifecycle
        ) VALUES (
            :session_id, :file_path, :cwd, :git_branch, :start_time, :end_time,
            :event_count, :total_input_tokens, :total_output_tokens,
            :total_cache_read_tokens, :total_cache_write_5m_tokens, :total_cache_write_1h_tokens,
            :notional_cost, :is_lifecycle
        )
        ON CONFLICT(session_id) DO UPDATE SET
            end_time = excluded.end_time,
            event_count = excluded.event_count,
            total_input_tokens = excluded.total_input_tokens,
            total_output_tokens = excluded.total_output_tokens,
            total_cache_read_tokens = excluded.total_cache_read_tokens,
            total_cache_write_5m_tokens = excluded.total_cache_write_5m_tokens,
            total_cache_write_1h_tokens = excluded.total_cache_write_1h_tokens,
            notional_cost = excluded.notional_cost,
            is_lifecycle = excluded.is_lifecycle
        """,
        row,
    )


def upsert_prompt(conn: sqlite3.Connection, prompt: dict):
    # Supply defaults for columns added in PR4 so callers don't need to set them
    row = {
        "has_subagents": 0,
        "subagent_fanout": 0,
        **prompt,
    }
    conn.execute(
        """
        INSERT INTO prompts (
            prompt_uuid, session_id, window_id, timestamp, model,
            total_input_tokens, total_output_tokens, total_cache_read_tokens,
            total_cache_write_5m_tokens, total_cache_write_1h_tokens,
            subagent_input_tokens, subagent_output_tokens,
            has_subagents, subagent_fanout,
            notional_cost, user_text
        ) VALUES (
            :prompt_uuid, :session_id, :window_id, :timestamp, :model,
            :total_input_tokens, :total_output_tokens, :total_cache_read_tokens,
            :total_cache_write_5m_tokens, :total_cache_write_1h_tokens,
            :subagent_input_tokens, :subagent_output_tokens,
            :has_subagents, :subagent_fanout,
            :notional_cost, :user_text
        )
        ON CONFLICT(prompt_uuid) DO UPDATE SET
            window_id = excluded.window_id,
            total_input_tokens = excluded.total_input_tokens,
            total_output_tokens = excluded.total_output_tokens,
            total_cache_read_tokens = excluded.total_cache_read_tokens,
            total_cache_write_5m_tokens = excluded.total_cache_write_5m_tokens,
            total_cache_write_1h_tokens = excluded.total_cache_write_1h_tokens,
            subagent_input_tokens = excluded.subagent_input_tokens,
            subagent_output_tokens = excluded.subagent_output_tokens,
            has_subagents = excluded.has_subagents,
            subagent_fanout = excluded.subagent_fanout,
            notional_cost = excluded.notional_cost
        """,
        row,
    )


def upsert_window(conn: sqlite3.Connection, window: dict):
    conn.execute(
        """
        INSERT INTO windows (
            window_id, start_time, end_time,
            total_input_tokens, total_output_tokens, total_cache_read_tokens,
            total_cache_write_5m_tokens, total_cache_write_1h_tokens,
            notional_cost, prompt_count
        ) VALUES (
            :window_id, :start_time, :end_time,
            :total_input_tokens, :total_output_tokens, :total_cache_read_tokens,
            :total_cache_write_5m_tokens, :total_cache_write_1h_tokens,
            :notional_cost, :prompt_count
        )
        ON CONFLICT(window_id) DO UPDATE SET
            end_time = excluded.end_time,
            total_input_tokens = excluded.total_input_tokens,
            total_output_tokens = excluded.total_output_tokens,
            total_cache_read_tokens = excluded.total_cache_read_tokens,
            total_cache_write_5m_tokens = excluded.total_cache_write_5m_tokens,
            total_cache_write_1h_tokens = excluded.total_cache_write_1h_tokens,
            notional_cost = excluded.notional_cost,
            prompt_count = excluded.prompt_count
        """,
        window,
    )


def get_ingest_state(conn: sqlite3.Connection, file_path: str) -> tuple[int, Optional[float]]:
    row = conn.execute(
        "SELECT last_offset, last_mtime FROM ingest_state WHERE file_path = ?",
        (file_path,)
    ).fetchone()
    if row:
        return row["last_offset"], row["last_mtime"]
    return 0, None


def set_ingest_state(conn: sqlite3.Connection, file_path: str, offset: int, mtime: float):
    conn.execute(
        """
        INSERT INTO ingest_state (file_path, last_offset, last_mtime)
        VALUES (?, ?, ?)
        ON CONFLICT(file_path) DO UPDATE SET
            last_offset = excluded.last_offset,
            last_mtime = excluded.last_mtime
        """,
        (file_path, offset, mtime),
    )


def reset_ingest_state(conn: sqlite3.Connection, file_path: Optional[str] = None):
    """Delete ingest state for one file (or all files) so the next parse re-reads from byte 0."""
    if file_path is not None:
        conn.execute("DELETE FROM ingest_state WHERE file_path = ?", (file_path,))
    else:
        conn.execute("DELETE FROM ingest_state")


# ---------------------------------------------------------------------------
# Run-grouping upserts (PR0)
# ---------------------------------------------------------------------------

def upsert_run(conn: sqlite3.Connection, run: dict):
    """Idempotent upsert for an orchestrator run, keyed on run_id."""
    conn.execute(
        """
        INSERT INTO runs (
            run_id, repo, branch, start_time, end_time,
            pr_count, total_notional_cost, status, source
        ) VALUES (
            :run_id, :repo, :branch, :start_time, :end_time,
            :pr_count, :total_notional_cost, :status, :source
        )
        ON CONFLICT(run_id) DO UPDATE SET
            end_time            = excluded.end_time,
            pr_count            = excluded.pr_count,
            total_notional_cost = excluded.total_notional_cost,
            status              = excluded.status
        """,
        run,
    )


def upsert_pr_run(conn: sqlite3.Connection, pr_run: dict):
    """Idempotent upsert for a per-PR result, keyed on (run_id, pr_number)."""
    conn.execute(
        """
        INSERT INTO pr_runs (
            run_id, pr_number, session_id, repo, branch,
            flag_status, status, review_score, notional_cost,
            total_tokens, runtime_minutes, loop_count, efficiency_score
        ) VALUES (
            :run_id, :pr_number, :session_id, :repo, :branch,
            :flag_status, :status, :review_score, :notional_cost,
            :total_tokens, :runtime_minutes, :loop_count, :efficiency_score
        )
        ON CONFLICT(run_id, pr_number) DO UPDATE SET
            session_id       = excluded.session_id,
            flag_status      = excluded.flag_status,
            status           = excluded.status,
            review_score     = excluded.review_score,
            notional_cost    = excluded.notional_cost,
            total_tokens     = excluded.total_tokens,
            runtime_minutes  = excluded.runtime_minutes,
            loop_count       = excluded.loop_count,
            efficiency_score = excluded.efficiency_score
        """,
        pr_run,
    )


# ---------------------------------------------------------------------------
# Budget Rules CRUD (C11, PR12)
# ---------------------------------------------------------------------------

def create_budget_rule(
    conn: sqlite3.Connection,
    scope_type: str,
    scope_value: Optional[str],
    cap_dollars: float,
    label: Optional[str] = None,
    enabled: bool = True,
) -> int:
    """Insert a new budget rule; returns the new row id."""
    now = datetime.now(timezone.utc).isoformat()
    cursor = conn.execute(
        """
        INSERT INTO budget_rules (scope_type, scope_value, cap_dollars, label, enabled, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (scope_type, scope_value, cap_dollars, label, int(enabled), now, now),
    )
    return cursor.lastrowid  # type: ignore[return-value]


def get_budget_rule(conn: sqlite3.Connection, rule_id: int) -> Optional[dict]:
    """Return a budget rule dict by id, or None if not found."""
    row = conn.execute("SELECT * FROM budget_rules WHERE id = ?", (rule_id,)).fetchone()
    return dict(row) if row else None


def list_budget_rules(conn: sqlite3.Connection) -> list[dict]:
    """Return all budget rules ordered by id."""
    rows = conn.execute("SELECT * FROM budget_rules ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def update_budget_rule(conn: sqlite3.Connection, rule_id: int, **kwargs) -> bool:
    """
    Update editable fields on a budget rule.
    Allowed fields: scope_type, scope_value, cap_dollars, label, enabled.
    Returns True if a row was updated.
    """
    allowed = {"scope_type", "scope_value", "cap_dollars", "label", "enabled"}
    updates = {k: v for k, v in kwargs.items() if k in allowed}
    if not updates:
        return False
    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [rule_id]
    cursor = conn.execute(
        f"UPDATE budget_rules SET {set_clause} WHERE id = ?",  # noqa: S608
        values,
    )
    return cursor.rowcount > 0


def delete_budget_rule(conn: sqlite3.Connection, rule_id: int) -> bool:
    """Delete a budget rule by id. Returns True if a row was deleted."""
    cursor = conn.execute("DELETE FROM budget_rules WHERE id = ?", (rule_id,))
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# command_events + artifacts (PR16)
# ---------------------------------------------------------------------------

def upsert_command_event(conn: sqlite3.Connection, event: dict):
    """Idempotent insert for a tool_use block (Bash, Task, etc.)."""
    conn.execute(
        """
        INSERT INTO command_events (
            event_uuid, session_id, tool_use_id, tool_name, command, agent_name, timestamp
        ) VALUES (
            :event_uuid, :session_id, :tool_use_id, :tool_name, :command, :agent_name, :timestamp
        )
        ON CONFLICT(tool_use_id) DO UPDATE SET
            event_uuid  = excluded.event_uuid,
            session_id  = excluded.session_id,
            tool_name   = excluded.tool_name,
            command     = excluded.command,
            agent_name  = excluded.agent_name
        """,
        event,
    )


def upsert_artifact(conn: sqlite3.Connection, artifact: dict):
    """Idempotent insert for a file-change tool_use (Edit/Write)."""
    conn.execute(
        """
        INSERT INTO artifacts (
            event_uuid, session_id, tool_use_id, artifact_type, file_path, timestamp
        ) VALUES (
            :event_uuid, :session_id, :tool_use_id, :artifact_type, :file_path, :timestamp
        )
        ON CONFLICT(tool_use_id) DO UPDATE SET
            event_uuid    = excluded.event_uuid,
            session_id    = excluded.session_id,
            artifact_type = excluded.artifact_type,
            file_path     = excluded.file_path
        """,
        artifact,
    )


def update_command_event_error(
    conn: sqlite3.Connection,
    tool_use_id: str,
    error_text: str,
    error_sig: str,
):
    """Mark a command_event as failed and store the normalized error."""
    conn.execute(
        """
        UPDATE command_events
        SET is_error = 1, error_text = ?, error_sig = ?
        WHERE tool_use_id = ?
        """,
        (error_text, error_sig, tool_use_id),
    )


# ---------------------------------------------------------------------------
# api_usage insert (PR13)
# ---------------------------------------------------------------------------

def insert_api_usage(
    conn: sqlite3.Connection,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_creation_tokens: int = 0,
    cost_usd: Optional[float] = None,
    source: str = "review",
) -> int:
    """Insert one real API call record; returns the new row id."""
    now = datetime.now(timezone.utc).isoformat()
    cursor = conn.execute(
        """
        INSERT INTO api_usage (
            timestamp, model, input_tokens, output_tokens,
            cache_read_tokens, cache_creation_tokens, cost_usd, source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (now, model, input_tokens, output_tokens,
         cache_read_tokens, cache_creation_tokens, cost_usd, source),
    )
    return cursor.lastrowid  # type: ignore[return-value]
