"""
SQLite storage. One DB, schema created idempotently on startup.

Tables:
  usage_buckets     — Admin Usage API time buckets (tokens, source A)
  cost_buckets      — Admin Cost API daily cost in USD cents (source A)
  transcript_events — local JSONL per-prompt drill-down (source C)
  otel_metrics      — scraped Claude Code OTEL counter snapshots (source B)
  import_runs       — audit of each ingest run
  settings          — persisted runtime config / cap overrides
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import settings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS usage_buckets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bucket_start TEXT NOT NULL,
    bucket_end   TEXT,
    bucket_width TEXT NOT NULL,
    model           TEXT,
    workspace_id    TEXT,
    api_key_id      TEXT,
    service_tier    TEXT,
    context_window  TEXT,
    uncached_input_tokens   INTEGER DEFAULT 0,
    cache_read_tokens       INTEGER DEFAULT 0,
    cache_creation_tokens   INTEGER DEFAULT 0,
    output_tokens           INTEGER DEFAULT 0,
    server_tool_use_json    TEXT,
    raw_json     TEXT,
    imported_at  TEXT NOT NULL,
    UNIQUE(bucket_start, bucket_width, model, workspace_id, api_key_id,
           service_tier, context_window)
);
CREATE INDEX IF NOT EXISTS idx_usage_start ON usage_buckets(bucket_start);
CREATE INDEX IF NOT EXISTS idx_usage_model ON usage_buckets(model);

CREATE TABLE IF NOT EXISTS cost_buckets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bucket_start TEXT NOT NULL,
    bucket_width TEXT NOT NULL DEFAULT '1d',
    workspace_id TEXT,
    description  TEXT,
    model        TEXT,
    cost_type    TEXT,
    currency     TEXT DEFAULT 'USD',
    amount_cents REAL DEFAULT 0,
    raw_json     TEXT,
    imported_at  TEXT NOT NULL,
    UNIQUE(bucket_start, workspace_id, description, cost_type)
);
CREATE INDEX IF NOT EXISTS idx_cost_start ON cost_buckets(bucket_start);

CREATE TABLE IF NOT EXISTS transcript_events (
    uuid TEXT PRIMARY KEY,
    session_id TEXT,
    project    TEXT,
    timestamp  TEXT,
    model      TEXT,
    is_sidechain INTEGER DEFAULT 0,
    cwd         TEXT,
    git_branch  TEXT,
    input_tokens          INTEGER DEFAULT 0,
    output_tokens         INTEGER DEFAULT 0,
    cache_read_tokens     INTEGER DEFAULT 0,
    cache_write_5m_tokens INTEGER DEFAULT 0,
    cache_write_1h_tokens INTEGER DEFAULT 0,
    notional_cost REAL,
    imported_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tx_session ON transcript_events(session_id);
CREATE INDEX IF NOT EXISTS idx_tx_ts ON transcript_events(timestamp);

CREATE TABLE IF NOT EXISTS ingest_state (
    file_path TEXT PRIMARY KEY,
    last_offset INTEGER DEFAULT 0,
    last_mtime  REAL
);

CREATE TABLE IF NOT EXISTS otel_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scraped_at  TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    labels_json TEXT,
    value       REAL
);
CREATE INDEX IF NOT EXISTS idx_otel_name ON otel_metrics(metric_name);
CREATE INDEX IF NOT EXISTS idx_otel_at ON otel_metrics(scraped_at);

CREATE TABLE IF NOT EXISTS import_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    rows   INTEGER DEFAULT 0,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def _ensure_parent(path: str) -> None:
    p = Path(path)
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)


def get_conn() -> sqlite3.Connection:
    _ensure_parent(settings.database_path)
    conn = sqlite3.connect(settings.database_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def conn_ctx() -> Iterator[sqlite3.Connection]:
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with conn_ctx() as conn:
        conn.executescript(_SCHEMA)


# ── settings persistence ─────────────────────────────────────────────────────

def get_setting(key: str, default: str | None = None) -> str | None:
    with conn_ctx() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with conn_ctx() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def all_settings() -> dict[str, str]:
    with conn_ctx() as conn:
        return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}


# ── import run audit ─────────────────────────────────────────────────────────

def start_run(source: str, started_at: str) -> int:
    with conn_ctx() as conn:
        cur = conn.execute(
            "INSERT INTO import_runs(source, started_at, status) VALUES(?, ?, 'running')",
            (source, started_at),
        )
        return int(cur.lastrowid)


def finish_run(run_id: int, finished_at: str, status: str, rows: int, detail: str = "") -> None:
    with conn_ctx() as conn:
        conn.execute(
            "UPDATE import_runs SET finished_at=?, status=?, rows=?, detail=? WHERE id=?",
            (finished_at, status, rows, detail[:2000], run_id),
        )


def recent_runs(limit: int = 20) -> list[dict]:
    with conn_ctx() as conn:
        rows = conn.execute(
            "SELECT * FROM import_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
