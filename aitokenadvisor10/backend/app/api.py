"""FastAPI routes: dashboard aggregates, source status, import triggers, settings."""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query

from . import caps, db
from .config import settings
from .pricing import estimate_cost, known_models
from .sources import admin_usage, otel, transcripts

router = APIRouter(prefix="/api")


# ── health & sources ─────────────────────────────────────────────────────────

@router.get("/health")
def health() -> dict:
    return {"status": "ok", "version": "0.1.0"}


def _count(conn, table: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"])


@router.get("/sources")
def sources() -> dict:
    with db.conn_ctx() as conn:
        usage_rows = _count(conn, "usage_buckets")
        cost_rows = _count(conn, "cost_buckets")
        tx_rows = _count(conn, "transcript_events")
        otel_rows = _count(conn, "otel_metrics")
    runs = db.recent_runs(10)
    last_by_source: dict[str, dict] = {}
    for r in runs:
        last_by_source.setdefault(r["source"], r)
    return {
        "admin_api": {
            "enabled": settings.admin_enabled,
            "usage_rows": usage_rows,
            "cost_rows": cost_rows,
            "last_run": last_by_source.get("admin_api"),
            "note": None if settings.admin_enabled
            else "Set ANTHROPIC_ADMIN_KEY to enable authoritative cost + tokens.",
        },
        "otel": {
            "enabled": True,
            "endpoint": settings.otel_prometheus_url,
            "series_rows": otel_rows,
            "last_run": last_by_source.get("otel"),
        },
        "transcripts": {
            "enabled": True,
            "data_dir": settings.claude_data_dir,
            "events": tx_rows,
            "last_run": last_by_source.get("transcripts"),
        },
    }


@router.post("/import")
def trigger_import(source: str = Query("all", pattern="^(all|admin|otel|transcripts)$")) -> dict:
    results: dict[str, dict] = {}
    if source in ("all", "admin"):
        results["admin_api"] = (
            admin_usage.import_all() if settings.admin_enabled
            else {"ok": False, "error": "ANTHROPIC_ADMIN_KEY not configured", "skipped": True}
        )
    if source in ("all", "transcripts"):
        results["transcripts"] = transcripts.import_all()
    if source in ("all", "otel"):
        results["otel"] = otel.import_all()
    return {"results": results}


@router.get("/runs")
def runs(limit: int = 20) -> list[dict]:
    return db.recent_runs(limit)


# ── dashboard aggregates ─────────────────────────────────────────────────────

@router.get("/summary")
def summary() -> dict:
    with db.conn_ctx() as conn:
        cost = conn.execute(
            "SELECT COALESCE(SUM(amount_cents),0) AS cents, MIN(bucket_start) AS first, "
            "MAX(bucket_start) AS last FROM cost_buckets"
        ).fetchone()
        tok = conn.execute(
            "SELECT COALESCE(SUM(uncached_input_tokens + cache_read_tokens + "
            "cache_creation_tokens + output_tokens),0) AS total FROM usage_buckets"
        ).fetchone()
        tx = conn.execute(
            "SELECT COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens + "
            "cache_write_5m_tokens + cache_write_1h_tokens),0) AS total, "
            "COUNT(DISTINCT session_id) AS sessions FROM transcript_events"
        ).fetchone()
    return {
        "total_cost_usd": round((cost["cents"] or 0) / 100.0, 4),
        "cost_range": {"first": cost["first"], "last": cost["last"]},
        "admin_total_tokens": int(tok["total"] or 0),
        "transcript_total_tokens": int(tx["total"] or 0),
        "transcript_sessions": int(tx["sessions"] or 0),
        "admin_enabled": settings.admin_enabled,
    }


@router.get("/cost/timeseries")
def cost_timeseries() -> dict:
    with db.conn_ctx() as conn:
        rows = conn.execute(
            "SELECT substr(bucket_start,1,10) AS day, COALESCE(SUM(amount_cents),0) AS cents "
            "FROM cost_buckets GROUP BY day ORDER BY day"
        ).fetchall()
    return {"series": [{"day": r["day"], "cost_usd": round(r["cents"] / 100.0, 4)} for r in rows]}


@router.get("/usage/timeseries")
def usage_timeseries() -> dict:
    with db.conn_ctx() as conn:
        rows = conn.execute(
            """
            SELECT substr(bucket_start,1,10) AS day,
                   COALESCE(SUM(uncached_input_tokens),0) AS input,
                   COALESCE(SUM(cache_read_tokens),0) AS cache_read,
                   COALESCE(SUM(cache_creation_tokens),0) AS cache_write,
                   COALESCE(SUM(output_tokens),0) AS output
            FROM usage_buckets GROUP BY day ORDER BY day
            """
        ).fetchall()
    return {"series": [dict(r) for r in rows]}


@router.get("/usage/by_model")
def usage_by_model() -> dict:
    with db.conn_ctx() as conn:
        rows = conn.execute(
            """
            SELECT COALESCE(model,'(unknown)') AS model,
                   COALESCE(SUM(uncached_input_tokens),0) AS input,
                   COALESCE(SUM(cache_read_tokens),0) AS cache_read,
                   COALESCE(SUM(cache_creation_tokens),0) AS cache_write,
                   COALESCE(SUM(output_tokens),0) AS output
            FROM usage_buckets GROUP BY model ORDER BY (input+cache_read+cache_write+output) DESC
            """
        ).fetchall()
        cost_rows = conn.execute(
            "SELECT COALESCE(model,'(unknown)') AS model, COALESCE(SUM(amount_cents),0) AS cents "
            "FROM cost_buckets GROUP BY model"
        ).fetchall()
    cost_by_model = {r["model"]: round(r["cents"] / 100.0, 4) for r in cost_rows}
    out = []
    for r in rows:
        d = dict(r)
        d["total_tokens"] = d["input"] + d["cache_read"] + d["cache_write"] + d["output"]
        d["cost_usd"] = cost_by_model.get(r["model"])
        d["est_cost_usd"] = estimate_cost(
            r["model"], input_tokens=d["input"], output_tokens=d["output"],
            cache_read_tokens=d["cache_read"], cache_write_5m_tokens=d["cache_write"],
        )
        out.append(d)
    return {"models": out}


@router.get("/usage/by_project")
def usage_by_project() -> dict:
    """Per-project token + notional cost, from local transcripts (source C)."""
    with db.conn_ctx() as conn:
        rows = conn.execute(
            """
            SELECT COALESCE(project,'(unknown)') AS project,
                   COUNT(*) AS turns,
                   COUNT(DISTINCT session_id) AS sessions,
                   COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens
                          + cache_write_5m_tokens + cache_write_1h_tokens),0) AS total_tokens,
                   COALESCE(SUM(notional_cost),0) AS notional_cost
            FROM transcript_events GROUP BY project
            ORDER BY total_tokens DESC
            """
        ).fetchall()
    return {"projects": [dict(r) for r in rows]}


@router.get("/sessions")
def sessions(limit: int = 100) -> dict:
    with db.conn_ctx() as conn:
        rows = conn.execute(
            """
            SELECT session_id,
                   MAX(project) AS project,
                   MAX(git_branch) AS git_branch,
                   MIN(timestamp) AS started,
                   MAX(timestamp) AS ended,
                   COUNT(*) AS turns,
                   COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens
                          + cache_write_5m_tokens + cache_write_1h_tokens),0) AS total_tokens,
                   COALESCE(SUM(notional_cost),0) AS notional_cost
            FROM transcript_events WHERE session_id != ''
            GROUP BY session_id ORDER BY ended DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return {"sessions": [dict(r) for r in rows]}


@router.get("/caps")
def caps_status() -> dict:
    return caps.status()


@router.get("/otel/latest")
def otel_latest() -> dict:
    """Latest scraped value per claude_code_* series."""
    with db.conn_ctx() as conn:
        rows = conn.execute(
            """
            SELECT metric_name, labels_json, value, scraped_at
            FROM otel_metrics
            WHERE id IN (SELECT MAX(id) FROM otel_metrics GROUP BY metric_name, labels_json)
            ORDER BY metric_name
            """
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["labels"] = json.loads(d.pop("labels_json") or "{}")
        except json.JSONDecodeError:
            d["labels"] = {}
        out.append(d)
    return {"metrics": out}


# ── settings ─────────────────────────────────────────────────────────────────

@router.get("/settings")
def get_settings() -> dict:
    overrides = db.all_settings()
    return {
        "admin_enabled": settings.admin_enabled,
        "claude_data_dir": settings.claude_data_dir,
        "otel_prometheus_url": settings.otel_prometheus_url,
        "admin_import_days": settings.admin_import_days,
        "cap_5h_window_tokens": caps.window_cap(),
        "cap_weekly_tokens": caps.weekly_cap(),
        "known_models": known_models(),
        "overrides": overrides,
    }


_ALLOWED_SETTINGS = {"cap_5h_window_tokens", "cap_weekly_tokens"}


@router.put("/settings")
def put_settings(payload: dict) -> dict:
    for key, value in payload.items():
        if key not in _ALLOWED_SETTINGS:
            raise HTTPException(400, f"Setting '{key}' is not writable")
        db.set_setting(key, str(value))
    return {"ok": True, "overrides": db.all_settings()}
