"""
FastAPI application for ClaudeTokenAdvisor.
Run with: uvicorn backend.api:app --reload --port 8000
"""
import logging
import threading
from datetime import datetime, timezone, timedelta
from typing import Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel, field_validator

from .config import settings, load_pricing
from .db import (
    get_conn, init_db,
    create_budget_rule, get_budget_rule, list_budget_rules,
    update_budget_rule, delete_budget_rule,
)
from .parser import parse_all
from .sessions import rebuild_all, incremental_rebuild
from .limits import get_caps, all_known_tiers, detect_tier
from .reviewer import get_cached_review, run_review, MODEL_SONNET, MODEL_OPUS, MODEL_HAIKU
from .export import (
    export_windows_csv, export_sessions_csv, export_prompts_csv,
    export_cost_by_repo_csv, export_cost_by_branch_csv, export_cost_by_task_csv,
    export_recommendations_csv, export_risk_history_csv,
)
from .budgets import VALID_SCOPE_TYPES, evaluate_budget_rules

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run ingest on startup."""
    logger.info("Startup: initializing DB and ingesting transcripts...")
    try:
        init_db()
        parse_all()
        rebuild_all()
        logger.info("Startup ingest complete.")
    except Exception as e:  # noqa: BLE001
        logger.error("Startup ingest failed (non-fatal): %s", e)
    yield


# Process-level lock: only one ingest/rebuild runs at a time (BUG-6)
_INGEST_LOCK = threading.Lock()

app = FastAPI(
    title="ClaudeTokenAdvisor",
    description="Local web app to track and score Claude Code token usage",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:5175",
        "http://localhost:5176",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
        "http://127.0.0.1:5175",
        "http://127.0.0.1:5176",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _row_to_dict(row) -> dict:
    return dict(row) if row else {}


def _rows_to_list(rows) -> list[dict]:
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Routes: Windows
# ---------------------------------------------------------------------------

@app.get("/windows")
def list_windows(include_lifecycle: bool = Query(False)):
    """List all 5-hour usage windows, newest first, with token/cost rollups."""
    conn = get_conn()
    try:
        if include_lifecycle:
            rows = conn.execute(
                "SELECT * FROM windows ORDER BY start_time DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT w.* FROM windows w
                WHERE EXISTS (
                    SELECT 1 FROM prompts p
                    JOIN sessions s ON s.session_id = p.session_id
                    WHERE p.window_id = w.window_id AND s.is_lifecycle = 0
                )
                ORDER BY w.start_time DESC
                """
            ).fetchall()
        return {"windows": _rows_to_list(rows)}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Sessions
# ---------------------------------------------------------------------------

@app.get("/sessions")
def list_sessions(include_lifecycle: bool = Query(False)):
    """List Claude Code sessions with start/end, cwd, branch, totals."""
    conn = get_conn()
    try:
        if include_lifecycle:
            rows = conn.execute("SELECT * FROM sessions ORDER BY start_time DESC").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM sessions WHERE is_lifecycle = 0 ORDER BY start_time DESC"
            ).fetchall()
        return {"sessions": _rows_to_list(rows)}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Prompts
# ---------------------------------------------------------------------------

@app.get("/prompts")
def list_prompts(
    window_id: Optional[str] = Query(None),
    session_id: Optional[str] = Query(None),
):
    """List prompts filtered by window or session, with score if available."""
    conn = get_conn()
    try:
        query = """
            SELECT p.*, r.score AS review_score
            FROM prompts p
            LEFT JOIN reviews r ON r.prompt_uuid = p.prompt_uuid
        """
        params: list = []
        conditions = []
        if window_id:
            conditions.append("p.window_id = ?")
            params.append(window_id)
        if session_id:
            conditions.append("p.session_id = ?")
            params.append(session_id)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY p.timestamp DESC"
        rows = conn.execute(query, params).fetchall()
        return {"prompts": _rows_to_list(rows)}
    finally:
        conn.close()


@app.get("/prompts/{prompt_uuid}")
def get_prompt(prompt_uuid: str):
    """
    Full drill-down: user text, per-turn usage, subagent rollup, cost breakdown,
    and AI review result (if already run).
    """
    conn = get_conn()
    try:
        prompt_row = conn.execute(
            "SELECT * FROM prompts WHERE prompt_uuid = ?", (prompt_uuid,)
        ).fetchone()
        if not prompt_row:
            raise HTTPException(status_code=404, detail="Prompt not found")

        prompt = _row_to_dict(prompt_row)

        # initial_prompt_share: this prompt's cost vs. the parent session total
        session_row = conn.execute(
            "SELECT notional_cost FROM sessions WHERE session_id = ?",
            (prompt["session_id"],),
        ).fetchone()
        session_cost = (session_row["notional_cost"] or 0.0) if session_row else 0.0
        prompt_cost = prompt.get("notional_cost") or 0.0
        pct_of_session = (
            round(prompt_cost / session_cost * 100.0, 2) if session_cost > 0 else None
        )
        initial_prompt_share = {
            "prompt_notional_cost": prompt_cost,
            "session_notional_cost": session_cost,
            "pct_of_session": pct_of_session,
            "flag_optimize_loop": pct_of_session is not None and pct_of_session < 10.0,
        }

        # Per-turn events (assistant turns in this session after this user turn)
        # We grab all assistant events for this session after the prompt timestamp
        # and before the next user event timestamp
        next_user = conn.execute(
            """
            SELECT timestamp FROM events
            WHERE session_id = ? AND event_type = 'user' AND timestamp > ?
            ORDER BY timestamp ASC LIMIT 1
            """,
            (prompt["session_id"], prompt["timestamp"]),
        ).fetchone()
        next_ts = next_user["timestamp"] if next_user else "9999-12-31"

        turns = conn.execute(
            """
            SELECT uuid, timestamp, model, is_sidechain,
                   input_tokens, output_tokens, cache_read_input_tokens,
                   cache_write_5m_tokens, cache_write_1h_tokens, notional_cost
            FROM events
            WHERE session_id = ?
              AND event_type = 'assistant'
              AND timestamp >= ?
              AND timestamp < ?
            ORDER BY timestamp ASC
            """,
            (prompt["session_id"], prompt["timestamp"], next_ts),
        ).fetchall()

        # Cost formula breakdown
        cost_breakdown = _build_cost_breakdown(prompt)

        # Existing review
        review = get_cached_review(prompt_uuid)

        return {
            "prompt": prompt,
            "turns": _rows_to_list(turns),
            "cost_breakdown": cost_breakdown,
            "initial_prompt_share": initial_prompt_share,
            "review": review,
        }
    finally:
        conn.close()


def _build_cost_breakdown(prompt: dict) -> dict:
    """Build the cost formula breakdown for a prompt."""
    from .pricing import compute_turn_cost, _rates  # noqa: PLC0415
    model = prompt.get("model")
    rates = _rates()
    r = rates.get(model, {}) if model else {}

    inp = prompt.get("total_input_tokens", 0) or 0
    out = prompt.get("total_output_tokens", 0) or 0
    cr = prompt.get("total_cache_read_tokens", 0) or 0
    cw5 = prompt.get("total_cache_write_5m_tokens", 0) or 0
    cw1 = prompt.get("total_cache_write_1h_tokens", 0) or 0

    def dollars(tokens, rate):
        return round(tokens * rate / 1_000_000, 6) if rate else None

    return {
        "model": model,
        "model_known": model in rates if model else False,
        "rates": r,
        "components": {
            "input": {"tokens": inp, "rate_per_1m": r.get("input"), "cost": dollars(inp, r.get("input", 0))},
            "output": {"tokens": out, "rate_per_1m": r.get("output"), "cost": dollars(out, r.get("output", 0))},
            "cache_read": {"tokens": cr, "rate_per_1m": r.get("cache_read"), "cost": dollars(cr, r.get("cache_read", 0))},
            "cache_write_5m": {"tokens": cw5, "rate_per_1m": r.get("cache_write_5m"), "cost": dollars(cw5, r.get("cache_write_5m", 0))},
            "cache_write_1h": {"tokens": cw1, "rate_per_1m": r.get("cache_write_1h"), "cost": dollars(cw1, r.get("cache_write_1h", 0))},
        },
        "total_notional_cost": prompt.get("notional_cost"),
        "note": "Notional only — user is on Pro/Max subscription",
    }


# ---------------------------------------------------------------------------
# Routes: PR14 — Subagent multiplier / fan-out analytics
# ---------------------------------------------------------------------------

# Multiplier thresholds for warnings
_MULTIPLIER_WARN = 2.0
_MULTIPLIER_HIGH = 3.0
_FANOUT_WARN = 5
_FANOUT_HIGH = 10

import re as _re
_AGENT_LABEL_RE = _re.compile(r'agent-(\d+)', _re.IGNORECASE)


def _agent_label(file_path: str) -> str:
    """Extract 'Agent N' label from a subagent file path."""
    m = _AGENT_LABEL_RE.search(file_path or "")
    return f"Agent {m.group(1)}" if m else "Subagent"


@app.get("/prompts/{prompt_uuid}/fanout")
def get_prompt_fanout(prompt_uuid: str):
    """
    PR14: subagent multiplier, fan-out count, per-subagent cost bars, fan-out tree.

    multiplier = total_cost / parent_only_cost  (parent_only = total - subagent portion)
    Returns warnings when multiplier or fan-out exceed advisory thresholds.
    """
    conn = get_conn()
    try:
        prompt_row = conn.execute(
            "SELECT * FROM prompts WHERE prompt_uuid = ?", (prompt_uuid,)
        ).fetchone()
        if not prompt_row:
            raise HTTPException(status_code=404, detail="Prompt not found")

        prompt = _row_to_dict(prompt_row)
        session_id = prompt["session_id"]

        # Prompt time-window end: next user event (or far future)
        next_user = conn.execute(
            """
            SELECT timestamp FROM events
            WHERE session_id = ? AND event_type = 'user' AND timestamp > ?
            ORDER BY timestamp ASC LIMIT 1
            """,
            (session_id, prompt["timestamp"]),
        ).fetchone()
        next_ts = next_user["timestamp"] if next_user else "9999-12-31"

        # Sidechain events whose file_path contains the parent session_id UUID
        # (subagent path: .../<parent-uuid>/subagents/agent-N.jsonl)
        like_pattern = f"%{session_id}%"
        sub_rows = conn.execute(
            """
            SELECT
                session_id  AS sub_session_id,
                file_path,
                SUM(input_tokens)                   AS input_tokens,
                SUM(output_tokens)                  AS output_tokens,
                SUM(COALESCE(notional_cost, 0.0))   AS notional_cost,
                COUNT(*)                            AS turn_count
            FROM events
            WHERE is_sidechain = 1
              AND event_type   = 'assistant'
              AND file_path    LIKE ?
              AND timestamp   >= ?
              AND timestamp    < ?
            GROUP BY session_id
            ORDER BY notional_cost DESC
            """,
            (like_pattern, prompt["timestamp"], next_ts),
        ).fetchall()

        per_subagent = [dict(r) for r in sub_rows]
        for s in per_subagent:
            s["label"] = _agent_label(s.get("file_path", ""))

        # Cost accounting
        total_cost: float = prompt.get("notional_cost") or 0.0
        subagent_total_cost: float = sum(s["notional_cost"] for s in per_subagent)
        parent_only_cost: float = total_cost - subagent_total_cost

        if parent_only_cost > 0:
            multiplier = round(total_cost / parent_only_cost, 4)
        elif total_cost > 0:
            multiplier = None  # all cost is subagent — undefined parent baseline
        else:
            multiplier = 1.0   # no-cost prompt → no amplification

        # Cost percentages for bars
        for s in per_subagent:
            s["cost_pct"] = round(s["notional_cost"] / total_cost * 100, 1) if total_cost > 0 else 0.0

        fanout_count: int = prompt.get("subagent_fanout", 0) or 0

        # Fan-out tree
        tree = {
            "id": session_id,
            "label": "Parent",
            "notional_cost": round(total_cost, 6),
            "parent_only_cost": round(parent_only_cost, 6),
            "children": [
                {
                    "id": s["sub_session_id"],
                    "label": s["label"],
                    "notional_cost": round(s["notional_cost"], 6),
                    "input_tokens": s["input_tokens"],
                    "output_tokens": s["output_tokens"],
                    "turn_count": s["turn_count"],
                    "cost_pct": s["cost_pct"],
                }
                for s in per_subagent
            ],
        }

        # Warnings
        warnings = []
        if multiplier is not None:
            if multiplier >= _MULTIPLIER_HIGH:
                warnings.append({
                    "level": "high",
                    "message": f"Subagents multiplied cost {multiplier:.1f}× — consider reducing agent fan-out.",
                })
            elif multiplier >= _MULTIPLIER_WARN:
                warnings.append({
                    "level": "medium",
                    "message": f"Subagents multiplied cost {multiplier:.1f}× — monitor agent spending.",
                })
        if fanout_count >= _FANOUT_HIGH:
            warnings.append({
                "level": "high",
                "message": f"High fan-out ({fanout_count} subagents) — significant parallelism cost.",
            })
        elif fanout_count >= _FANOUT_WARN:
            warnings.append({
                "level": "medium",
                "message": f"Fan-out of {fanout_count} subagents detected.",
            })

        return {
            "prompt_uuid": prompt_uuid,
            "has_subagents": bool(prompt.get("has_subagents")),
            "fanout_count": fanout_count,
            "total_cost": round(total_cost, 6),
            "parent_only_cost": round(parent_only_cost, 6),
            "subagent_total_cost": round(subagent_total_cost, 6),
            "multiplier": multiplier,
            "per_subagent": per_subagent,
            "tree": tree,
            "warnings": warnings,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: AI Review
# ---------------------------------------------------------------------------

@app.post("/prompts/{prompt_uuid}/review")
def trigger_review(
    prompt_uuid: str,
    model: str = Query(MODEL_SONNET),
):
    """
    Run (or refresh) the AI advisory review for one prompt.
    On-demand only — never called automatically.
    """
    if model not in (MODEL_SONNET, MODEL_OPUS, MODEL_HAIKU):
        model = MODEL_SONNET

    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM prompts WHERE prompt_uuid = ?", (prompt_uuid,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Prompt not found")
        prompt = _row_to_dict(row)
    finally:
        conn.close()

    user_text = prompt.get("user_text") or ""
    if not user_text.strip():
        raise HTTPException(status_code=422, detail="Prompt text is empty")

    token_summary = {k: prompt.get(k, 0) for k in (
        "total_input_tokens", "total_output_tokens", "total_cache_read_tokens",
        "total_cache_write_5m_tokens", "total_cache_write_1h_tokens", "notional_cost",
    )}

    result, error = run_review(
        prompt_uuid=prompt_uuid,
        prompt_text=user_text,
        model_used=prompt.get("model"),
        token_summary=token_summary,
        review_model=model,
    )

    if error:
        raise HTTPException(status_code=503, detail=error)

    return {"review": result}


# ---------------------------------------------------------------------------
# Routes: Prompt Safety (FR-004 / FR-005)
# ---------------------------------------------------------------------------

_SAFETY_ENCODING_THRESHOLD = 1   # would_block when encoding_warning_count >= this
_SAFETY_TRUNCATION_THRESHOLD = 0.5  # would_block when truncation_score >= this


@app.get("/prompts/{prompt_uuid}/safety")
def get_prompt_safety(prompt_uuid: str):
    """
    Run encoding and truncation scans on a prompt's user_text.
    Advisory only — gating is the caller's responsibility via would_block.
    """
    from .promptcheck import run_safety_checks  # noqa: PLC0415
    import json  # noqa: PLC0415

    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT user_text, quality FROM prompts WHERE prompt_uuid = ?",
            (prompt_uuid,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Prompt not found")

        user_text = row["user_text"] or ""
        result = run_safety_checks(user_text)

        # Persist scan summary back into the quality column (additive)
        summary = {
            "encoding_warning_count": result["encoding"]["encoding_warning_count"],
            "truncation_score": result["truncation"]["truncation_score"],
            "would_block": result["would_block"],
        }
        conn.execute(
            "UPDATE prompts SET quality = ? WHERE prompt_uuid = ?",
            (json.dumps(summary), prompt_uuid),
        )
        conn.commit()

        return {
            "prompt_uuid": prompt_uuid,
            "encoding": result["encoding"],
            "truncation": result["truncation"],
            "would_block": result["would_block"],
        }
    finally:
        conn.close()


@app.get("/prompts/{prompt_uuid}/quality")
def get_prompt_quality(prompt_uuid: str):
    """
    FR-010 — Run deterministic quality checks on a prompt's user_text.
    Persists check map + score into prompts.quality; no API key required.
    """
    from .promptcheck import score_quality  # noqa: PLC0415
    import json  # noqa: PLC0415

    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT user_text, quality FROM prompts WHERE prompt_uuid = ?",
            (prompt_uuid,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Prompt not found")

        user_text = row["user_text"] or ""
        result = score_quality(user_text)

        # Merge with any existing quality data (e.g. safety scan summary)
        existing: dict = {}
        if row["quality"]:
            try:
                existing = json.loads(row["quality"])
            except (ValueError, TypeError):
                pass

        quality_data = {
            **existing,
            "checks": result["checks"],
            "deterministic_score": result["score"],
            "suggestions": result["suggestions"],
        }
        conn.execute(
            "UPDATE prompts SET quality = ? WHERE prompt_uuid = ?",
            (json.dumps(quality_data), prompt_uuid),
        )
        conn.commit()

        return {
            "prompt_uuid": prompt_uuid,
            "checks": result["checks"],
            "score": result["score"],
            "suggestions": result["suggestions"],
        }
    finally:
        conn.close()


@app.get("/quality/trends")
def get_quality_trends():
    """
    FR-010 — Weekly-bucketed average deterministic quality score.

    Only considers prompts that have been quality-scanned
    (prompts.quality has a deterministic_score field).
    Returns [{week, avg_score, count}] ordered chronologically.
    """
    import json  # noqa: PLC0415
    from collections import defaultdict  # noqa: PLC0415

    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT STRFTIME('%Y-W%W', timestamp) AS week, quality
            FROM prompts
            WHERE quality IS NOT NULL
            ORDER BY timestamp ASC
            """
        ).fetchall()

        weekly: dict = defaultdict(lambda: {"scores": [], "count": 0})
        for row in rows:
            week = row["week"]
            if not week:
                continue
            try:
                q = json.loads(row["quality"])
            except (ValueError, TypeError):
                continue
            score = q.get("deterministic_score")
            if score is None:
                continue
            weekly[week]["scores"].append(float(score))
            weekly[week]["count"] += 1

        trends = [
            {
                "week": week,
                "avg_score": round(sum(d["scores"]) / len(d["scores"]), 2),
                "count": d["count"],
            }
            for week, d in sorted(weekly.items())
            if d["count"] > 0
        ]

        return {"trends": trends}
    finally:
        conn.close()


@app.get("/prompts/safety/summary")
def get_safety_summary(
    encoding_min: int = Query(1, description="Min encoding warnings to flag"),
    truncation_min: float = Query(0.5, description="Min truncation score to flag"),
):
    """
    Batch summary: counts of prompts above encoding/truncation thresholds.
    Only considers prompts that have already been scanned (quality IS NOT NULL).
    """
    import json  # noqa: PLC0415

    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT prompt_uuid, quality FROM prompts WHERE quality IS NOT NULL"
        ).fetchall()

        encoding_flagged = 0
        truncation_flagged = 0
        both_flagged = 0
        total_scanned = 0

        for row in rows:
            try:
                q = json.loads(row["quality"])
            except (ValueError, TypeError):
                continue
            total_scanned += 1
            enc_flag = q.get("encoding_warning_count", 0) >= encoding_min
            trunc_flag = q.get("truncation_score", 0.0) >= truncation_min
            if enc_flag:
                encoding_flagged += 1
            if trunc_flag:
                truncation_flagged += 1
            if enc_flag and trunc_flag:
                both_flagged += 1

        return {
            "total_scanned": total_scanned,
            "encoding_flagged": encoding_flagged,
            "truncation_flagged": truncation_flagged,
            "both_flagged": both_flagged,
            "thresholds": {
                "encoding_min": encoding_min,
                "truncation_min": truncation_min,
            },
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Stats
# ---------------------------------------------------------------------------

@app.get("/stats")
def get_stats(
    window_id: Optional[str] = Query(None),
    include_lifecycle: bool = Query(False),
):
    """Aggregated data for charts."""
    conn = get_conn()
    try:
        # lifecycle_count is always the total, regardless of include_lifecycle
        lc_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM sessions WHERE is_lifecycle = 1"
        ).fetchone()
        lifecycle_count: int = lc_row["cnt"] if lc_row else 0

        # Build where clause
        conditions = []
        params: list = []
        if window_id:
            conditions.append("p.window_id = ?")
            params.append(window_id)
        if not include_lifecycle:
            conditions.append(
                "p.session_id NOT IN (SELECT session_id FROM sessions WHERE is_lifecycle = 1)"
            )
        params_where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

        # Tokens over time (per-prompt, chronological)
        time_rows = conn.execute(
            f"""
            SELECT p.timestamp, p.model,
                   p.total_input_tokens, p.total_output_tokens,
                   p.total_cache_read_tokens,
                   p.total_cache_write_5m_tokens + p.total_cache_write_1h_tokens AS total_cache_write_tokens,
                   p.notional_cost
            FROM prompts p
            {params_where}
            ORDER BY p.timestamp ASC
            """,
            params,
        ).fetchall()

        # Cost per prompt (top 20 most expensive)
        cost_rows = conn.execute(
            f"""
            SELECT p.prompt_uuid, p.timestamp, p.model, p.notional_cost,
                   p.total_input_tokens + p.total_output_tokens AS total_tokens
            FROM prompts p
            {params_where}
            ORDER BY p.notional_cost DESC NULLS LAST
            LIMIT 20
            """,
            params,
        ).fetchall()

        # Token split totals (for donut chart)
        split_row = conn.execute(
            f"""
            SELECT
                SUM(p.total_input_tokens) AS total_input,
                SUM(p.total_output_tokens) AS total_output,
                SUM(p.total_cache_read_tokens) AS total_cache_read,
                SUM(p.total_cache_write_5m_tokens + p.total_cache_write_1h_tokens) AS total_cache_write
            FROM prompts p
            {params_where}
            """,
            params,
        ).fetchone()

        return {
            "tokens_over_time": _rows_to_list(time_rows),
            "cost_per_prompt": _rows_to_list(cost_rows),
            "token_split": _row_to_dict(split_row) if split_row else {},
            "lifecycle_count": lifecycle_count,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Current usage (Accounts-and-usage parity)
# ---------------------------------------------------------------------------

@app.get("/usage/current")
def get_current_usage():
    """
    Active 5h window: tokens, % of cap (if known), reset countdown.
    Weekly per-model totals.
    """
    conn = get_conn()
    try:
        now = datetime.now(timezone.utc)

        # Active window = latest window whose end_time is within 5h of now
        # (or the most recent window overall)
        latest_window = conn.execute(
            "SELECT * FROM windows ORDER BY start_time DESC LIMIT 1"
        ).fetchone()

        active_window = None
        reset_in_seconds = None

        if latest_window:
            w = _row_to_dict(latest_window)
            window_start = _parse_ts(w.get("start_time"))
            if window_start:
                window_end = window_start + timedelta(hours=5)
                if now < window_end:
                    active_window = w
                    reset_in_seconds = int((window_end - now).total_seconds())

        # Caps
        caps = get_caps()
        cap_5h = caps.get("window_5h_tokens")

        # Weekly per-model (last 7 days)
        week_ago = (now - timedelta(days=7)).isoformat()
        model_rows = conn.execute(
            """
            SELECT model,
                   SUM(total_input_tokens + total_output_tokens +
                       total_cache_read_tokens + total_cache_write_5m_tokens +
                       total_cache_write_1h_tokens) AS total_tokens,
                   SUM(notional_cost) AS total_cost
            FROM prompts
            WHERE timestamp >= ?
              AND model IS NOT NULL
            GROUP BY model
            ORDER BY total_tokens DESC
            """,
            (week_ago,),
        ).fetchall()

        weekly_per_model = []
        for row in model_rows:
            r = _row_to_dict(row)
            model_name = r["model"]
            cap = caps.get("weekly_per_model", {}).get(model_name)
            pct = None
            if cap and r["total_tokens"]:
                pct = round(r["total_tokens"] / cap * 100, 1)
            weekly_per_model.append({
                **r,
                "weekly_cap": cap,
                "pct_of_weekly_cap": pct,
            })

        # Active window %
        active_window_pct = None
        if active_window and cap_5h:
            used = (
                (active_window.get("total_input_tokens") or 0)
                + (active_window.get("total_output_tokens") or 0)
                + (active_window.get("total_cache_read_tokens") or 0)
                + (active_window.get("total_cache_write_5m_tokens") or 0)
                + (active_window.get("total_cache_write_1h_tokens") or 0)
            )
            active_window_pct = round(used / cap_5h * 100, 1)

        return {
            "active_window": active_window,
            "active_window_pct": active_window_pct,
            "reset_in_seconds": reset_in_seconds,
            "cap_5h_tokens": cap_5h,
            "caps_known": caps.get("known", False),
            "tier": caps.get("tier"),
            "tier_label": caps.get("label"),
            "weekly_per_model": weekly_per_model,
            "caps": caps,
        }
    finally:
        conn.close()


def _parse_ts(ts: str) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Routes: Settings
# ---------------------------------------------------------------------------

@app.get("/settings")
def get_settings():
    """Return current settings (never returns the API key value itself)."""
    pricing = load_pricing()
    return {
        **settings.to_dict(),
        "pricing": pricing,
        "known_tiers": all_known_tiers(),
        "detected_tier": detect_tier(),
        "review_models": {
            "default": "claude-sonnet-4-6",
            "deep": "claude-opus-4-8",
            "auto": "claude-haiku-4-5",
        },
    }


@app.put("/settings")
def update_settings(data: dict):
    """Update mutable settings. Does not persist across server restart (no config file yet)."""
    settings.update(data)
    return {"ok": True, **settings.to_dict()}


# ---------------------------------------------------------------------------
# Routes: Export
# ---------------------------------------------------------------------------

@app.get("/export.csv")
def export_csv(
    scope: str = Query("windows"),
    window_id: Optional[str] = Query(None),
    session_id: Optional[str] = Query(None),
    days: int = Query(7, ge=1, le=365),
):
    """
    CSV export.
    scope=windows|sessions|prompts|cost_by_repo|cost_by_branch|cost_by_task|recommendations|risk_history
    days: look-back window for cost_by_* scopes (default 7).
    """
    if scope == "sessions":
        content = export_sessions_csv()
        filename = "sessions.csv"
    elif scope == "prompts":
        content = export_prompts_csv(window_id=window_id, session_id=session_id)
        filename = "prompts.csv"
    elif scope == "cost_by_repo":
        content = export_cost_by_repo_csv(days=days)
        filename = f"cost_by_repo_{days}d.csv"
    elif scope == "cost_by_branch":
        content = export_cost_by_branch_csv(days=days)
        filename = f"cost_by_branch_{days}d.csv"
    elif scope == "cost_by_task":
        content = export_cost_by_task_csv(days=days)
        filename = f"cost_by_task_{days}d.csv"
    elif scope == "recommendations":
        content = export_recommendations_csv()
        filename = "recommendations.csv"
    elif scope == "risk_history":
        content = export_risk_history_csv()
        filename = "risk_history.csv"
    else:
        content = export_windows_csv()
        filename = "windows.csv"

    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Routes: Ingest
# ---------------------------------------------------------------------------

@app.post("/ingest")
def trigger_ingest():
    """Incremental parse + rebuild: only sessions/windows touched by new events."""
    if not _INGEST_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Ingest already in progress")
    try:
        new_events = parse_all()
        stats = incremental_rebuild(new_events)
        return {
            "ok": True,
            "new_events": len(new_events),
            **stats,
        }
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Ingest failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        _INGEST_LOCK.release()


@app.post("/ingest/force-reparse")
def trigger_force_reparse():
    """Reset all ingest offsets and re-parse every file from byte 0 (BUG-3 force-reparse)."""
    if not _INGEST_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Ingest already in progress")
    try:
        new_events = parse_all(force_reparse=True)
        stats = rebuild_all()
        return {
            "ok": True,
            "new_events": len(new_events),
            **stats,
        }
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Force-reparse failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        _INGEST_LOCK.release()


# ---------------------------------------------------------------------------
# Routes: Advisor — Context Bloat (C3) + Compact/Clear/Split verdict (C4)
# ---------------------------------------------------------------------------

@app.get("/sessions/{session_id}/context-series")
def get_context_series(session_id: str):
    """
    C3 — Context Bloat Tracker: context-size-over-time for a session.

    Returns per-turn series, first-crossing timestamps for the 50k/100k/150k/180k
    bands, and a cost-growth ratio (last-half mean / first-half mean).
    All values are estimates — true context includes system prompt and tools
    not visible in JSONL transcripts.
    """
    from .advisor import compute_context_series  # noqa: PLC0415
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT timestamp, context_tokens_estimate, notional_cost
            FROM events
            WHERE session_id = ?
              AND event_type = 'assistant'
            ORDER BY timestamp ASC
            """,
            (session_id,),
        ).fetchall()
        if not rows:
            raise HTTPException(status_code=404, detail="Session not found or has no assistant events")

        events = [dict(r) for r in rows]
        result = compute_context_series(events)
        return {
            **result,
            "session_id": session_id,
            "note": (
                "context_tokens_estimate is an estimate (input + cache tokens); "
                "true context also includes system prompt and tool definitions."
            ),
        }
    finally:
        conn.close()


@app.post("/sessions/{session_id}/evaluate")
def evaluate_session_advisor(session_id: str):
    """
    C4 — Compact/Clear/Split engine: evaluate all advisor rules for a session
    and persist any triggered recommendations to the feed.

    Returns the primary verdict type ('clear_too_large', 'compact_recommended',
    'clear_on_context_change', 'split_recommended', or 'continue') plus the ids
    of any saved recommendation rows.
    """
    from .advisor import (  # noqa: PLC0415
        compute_context_series,
        compute_compact_clear_split_verdict,
        evaluate_session,
        save_recommendation,
    )
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT timestamp, context_tokens_estimate, notional_cost, repo_name, git_branch
            FROM events
            WHERE session_id = ?
              AND event_type = 'assistant'
            ORDER BY timestamp ASC
            """,
            (session_id,),
        ).fetchall()
        if not rows:
            raise HTTPException(status_code=404, detail="Session not found or has no assistant events")

        events = [dict(r) for r in rows]

        # Context series → peak
        series_data = compute_context_series(events)
        peak_context = series_data["peak_context_tokens"] or 0

        repo_names = [e["repo_name"] for e in events if e.get("repo_name")]
        branches = [e["git_branch"] for e in events if e.get("git_branch")]

        # Session-level cost (all event types)
        cost_row = conn.execute(
            "SELECT COALESCE(SUM(notional_cost), 0.0) AS total FROM events WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        session_cost = cost_row["total"] if cost_row else 0.0

        # Max subagent fan-out from prompts table
        fanout_row = conn.execute(
            "SELECT COALESCE(MAX(subagent_fanout), 0) AS max_fanout FROM prompts WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        max_fanout = fanout_row["max_fanout"] if fanout_row else 0

        saved_ids: list[int] = []

        # C4: primary compact/clear/split verdict (highest-priority rule wins)
        verdict_rec = compute_compact_clear_split_verdict(
            peak_context_tokens=peak_context,
            repo_names=repo_names,
            branches=branches,
            session_id=session_id,
        )
        if verdict_rec:
            saved_ids.append(save_recommendation(conn, verdict_rec))

        # Existing rules: context threshold + cost + fan-out (PR7 rules)
        for rec in evaluate_session(
            session_id=session_id,
            peak_context_tokens=peak_context,
            session_cost=session_cost,
            max_subagent_fanout=max_fanout,
        ):
            saved_ids.append(save_recommendation(conn, rec))

        conn.commit()

        return {
            "session_id": session_id,
            "peak_context_tokens": peak_context,
            "verdict": verdict_rec["type"] if verdict_rec else "continue",
            "recommendations_saved": len(saved_ids),
            "recommendation_ids": saved_ids,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Advisor recommendation feed (PR9)
# ---------------------------------------------------------------------------

@app.get("/recommendations/feed")
def get_recommendation_feed(
    session_id: Optional[str] = Query(None),
    window_hours: int = Query(24, ge=0),
    include_acknowledged: bool = Query(False),
):
    """
    C12 — Recommendation feed: newest/most-severe first, deduped by (session_id, type).

    window_hours: look-back window in hours (0 = all time, default 24).
    Acknowledged items are hidden unless include_acknowledged=true.
    Each item exposes: id, severity, type, message, reason, evidence, suggested_action,
    estimated_benefit, session_id, created_at, acknowledged.
    """
    from .advisor import get_feed  # noqa: PLC0415
    conn = get_conn()
    try:
        items = get_feed(
            conn,
            session_id=session_id,
            window_hours=window_hours,
            include_acknowledged=include_acknowledged,
        )
        return {
            "feed": items,
            "count": len(items),
            "window_hours": window_hours,
        }
    finally:
        conn.close()


@app.post("/recommendations/{rec_id}/acknowledge")
def acknowledge_feed_item(rec_id: int):
    """
    Mark a recommendation as acknowledged — hides it from the feed.
    Returns 404 if the id does not exist.
    """
    from .advisor import acknowledge_recommendation  # noqa: PLC0415
    conn = get_conn()
    try:
        updated = acknowledge_recommendation(conn, rec_id)
        conn.commit()
        if not updated:
            raise HTTPException(status_code=404, detail="Recommendation not found")
        return {"ok": True, "id": rec_id, "acknowledged": True}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Weekly Burn Forecast (C1, PR10)
# ---------------------------------------------------------------------------

@app.get("/forecast/weekly")
def get_weekly_forecast(emit_recommendations: bool = Query(True)):
    """
    C1 — Weekly burn forecast: projected weekly % at current pace.

    Returns:
    - by_model: per-model weekly tokens, cap, current %, projected %, and
      time-to-50/80/90/100% thresholds.
    - aggregate: total weekly tokens, rate, and projected total.
    - severity / advice: plain-English safe-to-continue recommendation.
    - reset_at / hours_to_reset: countdown to next weekly cap reset (Monday 00:00 UTC).

    When caps are unknown (tier unrecognised), percentage fields are null and
    only absolute totals + reset countdown are returned (no fake %).

    emit_recommendations=true (default): fires an advisor recommendation to the
    feed if projected_pct ≥ 80%; acknowledges or skips if already active.
    """
    from .forecast import compute_weekly_forecast, next_weekly_reset_utc  # noqa: PLC0415
    from .advisor import save_recommendation, get_feed  # noqa: PLC0415

    conn = get_conn()
    try:
        now = datetime.now(timezone.utc)
        reset_dt = next_weekly_reset_utc(now)
        hours_to_reset = (reset_dt - now).total_seconds() / 3600.0
        reset_at = reset_dt.isoformat()

        week_ago = (now - timedelta(days=7)).isoformat()
        day_ago  = (now - timedelta(hours=24)).isoformat()

        # Weekly tokens per model (last 7 days)
        weekly_rows = conn.execute(
            """
            SELECT model,
                   SUM(total_input_tokens + total_output_tokens +
                       total_cache_read_tokens + total_cache_write_5m_tokens +
                       total_cache_write_1h_tokens) AS total_tokens
            FROM prompts
            WHERE timestamp >= ? AND model IS NOT NULL
            GROUP BY model
            """,
            (week_ago,),
        ).fetchall()
        weekly_tokens_by_model: dict[str, int] = {
            r["model"]: (r["total_tokens"] or 0) for r in weekly_rows
        }

        # Rate: tokens per hour computed over last 24h per model
        rate_rows = conn.execute(
            """
            SELECT model,
                   SUM(total_input_tokens + total_output_tokens +
                       total_cache_read_tokens + total_cache_write_5m_tokens +
                       total_cache_write_1h_tokens) AS tokens_24h
            FROM prompts
            WHERE timestamp >= ? AND model IS NOT NULL
            GROUP BY model
            """,
            (day_ago,),
        ).fetchall()
        rate_per_hour_by_model: dict[str, float] = {
            r["model"]: (r["tokens_24h"] or 0) / 24.0 for r in rate_rows
        }
        # Ensure every model with weekly data has a rate entry (0 if no activity today)
        for m in weekly_tokens_by_model:
            rate_per_hour_by_model.setdefault(m, 0.0)

        caps = get_caps()
        caps_known: bool = caps.get("known", False)
        caps_by_model: dict[str, int] = caps.get("weekly_per_model", {}) if caps_known else {}

        forecast = compute_weekly_forecast(
            weekly_tokens_by_model=weekly_tokens_by_model,
            rate_per_hour_by_model=rate_per_hour_by_model,
            caps_by_model=caps_by_model,
            caps_known=caps_known,
            hours_to_reset=hours_to_reset,
            reset_at=reset_at,
            now=now,
        )

        # Emit feed recommendation when projected usage is concerning
        if emit_recommendations and caps_known:
            worst_pct = forecast.get("worst_projected_pct")
            if worst_pct is not None and worst_pct >= 80:
                severity = "critical" if worst_pct >= 95 else "warning"
                rec = {
                    "session_id": None,
                    "severity": severity,
                    "type": "weekly_burn_forecast",
                    "message": forecast["advice"],
                    "reason": (
                        f"Projected weekly usage is {worst_pct:.0f}% of cap "
                        f"at current burn rate of {forecast['aggregate']['rate_per_hour']:,.0f} tokens/h"
                    ),
                    "evidence": __import__("json").dumps({
                        "worst_projected_pct": worst_pct,
                        "hours_to_reset": round(hours_to_reset, 1),
                        "reset_at": reset_at,
                    }),
                    "suggested_action": (
                        "Stop non-essential automation until reset."
                        if worst_pct >= 95
                        else "Reduce subagents, run /compact, avoid long-context automation."
                    ),
                    "estimated_benefit": "Avoid hitting the weekly cap before reset",
                }
                save_recommendation(conn, rec)  # type: ignore[arg-type]
                conn.commit()

        return forecast
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Session Risk Score (C2, PR11)
# ---------------------------------------------------------------------------

@app.get("/sessions/{session_id}/risk")
def get_session_risk(
    session_id: str,
    emit_recommendation: bool = Query(True),
):
    """
    C2 — Session risk score: 0–100 weighted score with Low/Medium/High/Critical label.

    Available factors: context tokens (weight 30), subagent fan-out (25),
    weekly usage % (10), repeated errors (20), cost-since-last-change (15).
    partial_signals=False when all five factors are supplied (PR17).
    Distinct from AI prompt_score (returned by /prompts/{uuid}/review).

    When emit_recommendation=true (default): persists a feed recommendation when
    risk level is Medium or above, deduped by (session_id, type) in the feed.
    """
    from .risk import compute_session_risk  # noqa: PLC0415
    from .advisor import rule_session_risk, save_recommendation  # noqa: PLC0415
    from .runaway import get_runaway_evidence  # noqa: PLC0415

    conn = get_conn()
    try:
        # Confirm session exists
        session_row = conn.execute(
            "SELECT session_id FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if session_row is None:
            raise HTTPException(status_code=404, detail="Session not found")

        # Peak context tokens (assistant events only, same as C3)
        ctx_row = conn.execute(
            """
            SELECT COALESCE(MAX(context_tokens_estimate), 0) AS peak_context
            FROM events
            WHERE session_id = ?
              AND event_type = 'assistant'
              AND context_tokens_estimate IS NOT NULL
            """,
            (session_id,),
        ).fetchone()
        peak_context = (ctx_row["peak_context"] or 0) if ctx_row else 0

        # Max subagent fan-out from prompts table (PR4)
        fanout_row = conn.execute(
            "SELECT COALESCE(MAX(subagent_fanout), 0) AS max_fanout FROM prompts WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        max_fanout = (fanout_row["max_fanout"] or 0) if fanout_row else 0

        # Worst weekly usage % across all models (None when caps unknown)
        weekly_pct = _compute_worst_weekly_pct(conn)

        # PR17: repeated errors + cost-since-last-change from runaway evidence
        runaway_ev = get_runaway_evidence(conn, session_id)
        repeated_errors = runaway_ev["distinct_error_sigs"]
        cost_since_last_change = runaway_ev["cost_since_last_change"]

        risk = compute_session_risk(
            session_id=session_id,
            peak_context_tokens=peak_context,
            max_subagent_fanout=max_fanout,
            weekly_pct=weekly_pct,
            repeated_errors=repeated_errors,
            cost_since_last_change=cost_since_last_change,
        )

        if emit_recommendation:
            rec = rule_session_risk(
                session_id=session_id,
                peak_context_tokens=peak_context,
                max_subagent_fanout=max_fanout,
                weekly_pct=weekly_pct,
                repeated_errors=repeated_errors,
                cost_since_last_change=cost_since_last_change,
            )
            if rec:
                save_recommendation(conn, rec)
                conn.commit()

        return risk
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Runaway / wasted-loop detection (C8, CTA-024, PR17)
# ---------------------------------------------------------------------------

@app.get("/sessions/{session_id}/runaway")
def get_session_runaway(
    session_id: str,
    emit_recommendation: bool = Query(True),
):
    """
    C8 — Runaway/wasted-loop detection for a session.

    Rules (evaluated in priority order):
      1. distinct_error_sigs ≥ 3 AND no file changes → critical stop
      2. cost_since_last_change ≥ $2 AND events_since_last_change ≥ 20 → warning

    Evidence returned includes: error_count, distinct_error_sigs,
    last_file_change_ts, cost_since_last_change, events_since_last_change,
    total_session_cost, distinct_files_changed, cost_per_file_changed.

    When emit_recommendation=true (default): persists a critical/warning
    recommendation to the feed when runaway is detected.
    """
    from .runaway import detect_runaway  # noqa: PLC0415
    from .advisor import save_recommendation  # noqa: PLC0415

    conn = get_conn()
    try:
        session_row = conn.execute(
            "SELECT session_id FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if session_row is None:
            raise HTTPException(status_code=404, detail="Session not found")

        result = detect_runaway(conn, session_id)

        if emit_recommendation and result["is_runaway"]:
            import json as _json  # noqa: PLC0415
            rec = {
                "session_id": session_id,
                "severity": result["severity"],
                "type": f"runaway_{result['rule_triggered']}",
                "message": result["recommendation"],
                "reason": (
                    f"Rule '{result['rule_triggered']}' triggered. "
                    f"Evidence: {result['evidence']['distinct_error_sigs']} distinct errors, "
                    f"{result['evidence']['distinct_files_changed']} files changed, "
                    f"${result['evidence']['cost_since_last_change']:.4f} spent since last change."
                ),
                "evidence": _json.dumps(result["evidence"]),
                "suggested_action": (
                    "Save a handoff note and run /clear to start a fresh session."
                    if result["stop_recommended"]
                    else "Review what the session is doing; run /compact or /clear if stuck."
                ),
                "estimated_benefit": (
                    "Stop runaway spending; avoid wasted compute in error loops."
                ),
            }
            save_recommendation(conn, rec)  # type: ignore[arg-type]
            conn.commit()

        return result
    finally:
        conn.close()


def _compute_worst_weekly_pct(conn) -> Optional[float]:
    """
    Compute worst weekly usage % across all models.
    Returns None when caps are unknown (no fake percentages).
    """
    caps = get_caps()
    if not caps.get("known", False):
        return None
    weekly_caps: dict = caps.get("weekly_per_model", {})
    if not weekly_caps:
        return None

    now = datetime.now(timezone.utc)
    week_ago = (now - timedelta(days=7)).isoformat()

    rows = conn.execute(
        """
        SELECT model,
               SUM(total_input_tokens + total_output_tokens +
                   total_cache_read_tokens + total_cache_write_5m_tokens +
                   total_cache_write_1h_tokens) AS total_tokens
        FROM prompts
        WHERE timestamp >= ? AND model IS NOT NULL
        GROUP BY model
        """,
        (week_ago,),
    ).fetchall()

    worst: Optional[float] = None
    for row in rows:
        cap = weekly_caps.get(row["model"])
        if cap and cap > 0 and row["total_tokens"]:
            pct = row["total_tokens"] / cap * 100.0
            if worst is None or pct > worst:
                worst = pct
    return worst


# ---------------------------------------------------------------------------
# Routes: Admin / data minimization
# ---------------------------------------------------------------------------

@app.post("/admin/purge-raw-json")
def purge_raw_json():
    """
    Wipe all raw_json blobs stored in the events table (data minimization).
    New ingests no longer write raw_json (PR6), but this removes existing data.
    Irreversible — re-ingest from JSONL files if raw events are needed.
    """
    conn = get_conn()
    try:
        result = conn.execute(
            "UPDATE events SET raw_json = NULL WHERE raw_json IS NOT NULL"
        )
        conn.commit()
        return {"ok": True, "rows_purged": result.rowcount}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Budget Rules (C11, PR12)
# ---------------------------------------------------------------------------

class BudgetRuleCreate(BaseModel):
    scope_type: str
    scope_value: Optional[str] = None
    cap_dollars: float
    label: Optional[str] = None
    enabled: bool = True

    @field_validator("scope_type")
    @classmethod
    def validate_scope_type(cls, v: str) -> str:
        if v not in VALID_SCOPE_TYPES:
            raise ValueError(
                f"scope_type must be one of {sorted(VALID_SCOPE_TYPES)}"
            )
        return v

    @field_validator("cap_dollars")
    @classmethod
    def validate_cap(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("cap_dollars must be positive")
        return v


class BudgetRuleUpdate(BaseModel):
    scope_type: Optional[str] = None
    scope_value: Optional[str] = None
    cap_dollars: Optional[float] = None
    label: Optional[str] = None
    enabled: Optional[bool] = None


@app.get("/budget-rules")
def list_budget_rules_route():
    """C11 — List all budget rules (enabled and disabled)."""
    conn = get_conn()
    try:
        return {
            "budget_rules": list_budget_rules(conn),
            "note": (
                "ClaudeTokenAdvisor advises only — "
                "it cannot enforce a stop on a live Claude Code run."
            ),
        }
    finally:
        conn.close()


@app.post("/budget-rules", status_code=201)
def create_budget_rule_route(body: BudgetRuleCreate):
    """
    C11 — Create a budget rule.

    scope_type: 'session' | 'repo_daily' | 'repo_weekly' | 'automation_run'
    scope_value: repo name or session_id; null applies the cap to all.
    cap_dollars: soft cap in notional USD (positive).

    ClaudeTokenAdvisor advises only — it cannot enforce a stop on a live run.
    """
    conn = get_conn()
    try:
        rule_id = create_budget_rule(
            conn,
            scope_type=body.scope_type,
            scope_value=body.scope_value,
            cap_dollars=body.cap_dollars,
            label=body.label,
            enabled=body.enabled,
        )
        conn.commit()
        return {"budget_rule": get_budget_rule(conn, rule_id)}
    finally:
        conn.close()


@app.get("/budget-rules/status")
def get_budget_rules_status(emit_recommendations: bool = Query(True)):
    """
    C11 — Compute budget status for all enabled rules against current spend.

    Each over-budget rule emits one advisory recommendation to the feed,
    deduped by rule id (at most one active feed item per rule per window).

    ClaudeTokenAdvisor advises only — it cannot enforce a stop on a live
    Claude Code run. Notional spend values are estimates.
    """
    conn = get_conn()
    try:
        results = evaluate_budget_rules(conn, emit_recommendations=emit_recommendations)
        if emit_recommendations:
            conn.commit()
        return {
            "results": results,
            "count": len(results),
            "note": (
                "Notional spend values are estimates. "
                "ClaudeTokenAdvisor advises only — "
                "it cannot enforce a stop on a live Claude Code run."
            ),
        }
    finally:
        conn.close()


@app.get("/budget-rules/{rule_id}")
def get_budget_rule_route(rule_id: int):
    """C11 — Get a single budget rule by id."""
    conn = get_conn()
    try:
        rule = get_budget_rule(conn, rule_id)
        if not rule:
            raise HTTPException(status_code=404, detail="Budget rule not found")
        return {"budget_rule": rule}
    finally:
        conn.close()


@app.put("/budget-rules/{rule_id}")
def update_budget_rule_route(rule_id: int, body: BudgetRuleUpdate):
    """C11 — Update editable fields on a budget rule."""
    conn = get_conn()
    try:
        updates = body.model_dump(exclude_none=True)
        if not updates:
            raise HTTPException(status_code=422, detail="No fields to update")
        if "scope_type" in updates and updates["scope_type"] not in VALID_SCOPE_TYPES:
            raise HTTPException(
                status_code=422,
                detail=f"scope_type must be one of {sorted(VALID_SCOPE_TYPES)}",
            )
        if "cap_dollars" in updates and updates["cap_dollars"] <= 0:
            raise HTTPException(status_code=422, detail="cap_dollars must be positive")
        updated = update_budget_rule(conn, rule_id, **updates)
        if not updated:
            raise HTTPException(status_code=404, detail="Budget rule not found")
        conn.commit()
        return {"budget_rule": get_budget_rule(conn, rule_id)}
    finally:
        conn.close()


@app.delete("/budget-rules/{rule_id}", status_code=204)
def delete_budget_rule_route(rule_id: int):
    """C11 — Delete a budget rule by id."""
    conn = get_conn()
    try:
        deleted = delete_budget_rule(conn, rule_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Budget rule not found")
        conn.commit()
        return Response(status_code=204)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Cost by Repo / Branch / Task Type (C7, PR13)
# ---------------------------------------------------------------------------

@app.get("/cost/by-repo")
def cost_by_repo(days: int = Query(7, ge=1, le=365)):
    """
    C7 — Notional cost ranked by repo, newest {days} days.

    Uses events.repo_name (derived from cwd in PR5). Rows sorted cost DESC.
    All values are notional estimates.
    """
    from .classify import get_cost_by_repo  # noqa: PLC0415
    conn = get_conn()
    try:
        rows = get_cost_by_repo(conn, days=days)
        total = sum(r["total_cost"] for r in rows)
        return {
            "by_repo": rows,
            "total_cost": round(total, 6),
            "days": days,
            "note": "Notional cost — estimate only.",
        }
    finally:
        conn.close()


@app.get("/cost/by-branch")
def cost_by_branch(days: int = Query(7, ge=1, le=365)):
    """
    C7 — Notional cost ranked by git branch, newest {days} days.

    Rows sorted cost DESC. All values are notional estimates.
    """
    from .classify import get_cost_by_branch  # noqa: PLC0415
    conn = get_conn()
    try:
        rows = get_cost_by_branch(conn, days=days)
        total = sum(r["total_cost"] for r in rows)
        return {
            "by_branch": rows,
            "total_cost": round(total, 6),
            "days": days,
            "note": "Notional cost — estimate only.",
        }
    finally:
        conn.close()


@app.get("/cost/by-task")
def cost_by_task(days: int = Query(7, ge=1, le=365)):
    """
    C7 — Notional cost ranked by inferred task type, newest {days} days.

    Task type is classified per session from branch prefix > prompt keywords.
    User overrides (set via PUT /sessions/{id}/task-type) always win.
    Rows sorted cost DESC. All values are notional estimates.
    """
    from .classify import get_cost_by_task  # noqa: PLC0415
    conn = get_conn()
    try:
        rows = get_cost_by_task(conn, days=days)
        total = sum(r["total_cost"] for r in rows)
        return {
            "by_task": rows,
            "total_cost": round(total, 6),
            "days": days,
            "note": (
                "Task type is a heuristic — branch prefix > prompt keywords. "
                "Override per session via PUT /sessions/{id}/task-type. "
                "Notional cost — estimate only."
            ),
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Session task-type override (CTA-018)
# ---------------------------------------------------------------------------

class TaskTypeOverride(BaseModel):
    task_type: str

    @field_validator("task_type")
    @classmethod
    def validate_task_type(cls, v: str) -> str:
        from backend.classify import TASK_TYPES  # noqa: PLC0415
        if v not in TASK_TYPES:
            raise ValueError(
                f"task_type must be one of {sorted(TASK_TYPES)}"
            )
        return v


@app.get("/sessions/{session_id}/task-type")
def get_session_task_type(session_id: str):
    """
    Return the classified task type for a session.

    Shows whether the result comes from a user override, branch prefix, or keywords.
    Override wins over all heuristics.
    """
    from .classify import classify_session  # noqa: PLC0415
    conn = get_conn()
    try:
        # Verify session exists
        session_row = conn.execute(
            "SELECT session_id, git_branch FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if session_row is None:
            raise HTTPException(status_code=404, detail="Session not found")

        # First prompt text for keyword fallback
        prompt_row = conn.execute(
            """
            SELECT user_text FROM prompts
            WHERE session_id = ? AND user_text IS NOT NULL AND user_text != ''
            ORDER BY timestamp ASC LIMIT 1
            """,
            (session_id,),
        ).fetchone()
        prompt_text = prompt_row["user_text"] if prompt_row else None

        result = classify_session(
            conn,
            session_id=session_id,
            branch=session_row["git_branch"],
            prompt_text=prompt_text,
        )
        return {"session_id": session_id, **result}
    finally:
        conn.close()


@app.put("/sessions/{session_id}/task-type")
def set_session_task_type(session_id: str, body: TaskTypeOverride):
    """
    Set a user override for a session's task type.

    The override persists and wins over all heuristics (branch prefix, keywords).
    Use DELETE /sessions/{id}/task-type to revert to the heuristic.
    """
    from .classify import set_task_override  # noqa: PLC0415
    conn = get_conn()
    try:
        session_row = conn.execute(
            "SELECT session_id FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if session_row is None:
            raise HTTPException(status_code=404, detail="Session not found")
        set_task_override(conn, session_id, body.task_type)
        conn.commit()
        return {
            "session_id": session_id,
            "task_type": body.task_type,
            "override_active": True,
        }
    finally:
        conn.close()


@app.delete("/sessions/{session_id}/task-type", status_code=204)
def delete_session_task_type(session_id: str):
    """Remove user task-type override; reverts to heuristic classification."""
    from .classify import delete_task_override  # noqa: PLC0415
    conn = get_conn()
    try:
        deleted = delete_task_override(conn, session_id)
        if not deleted:
            raise HTTPException(
                status_code=404,
                detail="No override found for this session",
            )
        conn.commit()
        return Response(status_code=204)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Agent ROI ranking (C6 cost side, CTA-021, PR15)
# ---------------------------------------------------------------------------

@app.get("/agents/ranking")
def get_agents_ranking(days: int = Query(7, ge=1, le=365)):
    """
    C6 (cost side) — Rank subagent sessions by notional cost (descending).

    Each row: rank, session_id, label, total_cost, total_tokens,
    input_tokens, output_tokens, turn_count.
    roi=null and roi_note explain that output-side ROI is deferred to PR17.

    All notional cost values are estimates.
    """
    from .agents import get_agent_ranking, get_agent_ranking_aggregate  # noqa: PLC0415
    conn = get_conn()
    try:
        ranking = get_agent_ranking(conn, days=days)
        aggregate = get_agent_ranking_aggregate(conn, days=days)
        return {
            "ranking":   ranking,
            "aggregate": aggregate,
            "days":      days,
            "note": (
                "Ranks subagent (sidechain) sessions by notional cost. "
                "ROI = files changed / notional cost (higher is better). "
                "Notional cost — estimate only."
            ),
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Model recommendations by task type (C9, CTA-022, PR15)
# ---------------------------------------------------------------------------

@app.get("/model-recommendations/by-task")
def get_model_recommendations(
    days: int = Query(7, ge=1, le=365),
    run_id: Optional[str] = Query(None),
):
    """
    C9 — Recommended-vs-actual model by task type, with mismatch flag.

    Conservative recommendation: cheapest model adequate for the task type.
    has_mismatch=true when a costlier model was used for the majority of sessions.
    advice is a plain-English suggestion when a mismatch is detected.

    run_id: when supplied, restricts the analysis to sessions in that run (ignores days).

    Advisory only — ClaudeTokenAdvisor cannot enforce model choice.
    All notional cost values are estimates.
    """
    from .model_rec import (  # noqa: PLC0415
        get_model_recommendations_by_task,
        get_model_recommendations_aggregate,
        TASK_MODEL_RECOMMENDATIONS,
        ADVISORY_NOTE,
    )
    conn = get_conn()
    try:
        by_task = get_model_recommendations_by_task(conn, days=days, run_id=run_id)
        aggregate = get_model_recommendations_aggregate(conn, days=days)
        return {
            "by_task":              by_task,
            "aggregate":            aggregate,
            "recommendation_table": TASK_MODEL_RECOMMENDATIONS,
            "days":                 days,
            "run_id":               run_id,
            "note":                 ADVISORY_NOTE,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Run grouping (FR-002, PR2)
# ---------------------------------------------------------------------------

@app.get("/runs")
def list_runs():
    """FR-002 — List orchestration runs, newest first, with rollup totals."""
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM runs ORDER BY start_time DESC"
        ).fetchall()
        return {"runs": _rows_to_list(rows)}
    finally:
        conn.close()


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    """FR-002/FR-008/FR-009 — Parent run + child pr_runs with outcome metrics and efficiency flags."""
    from .efficiency import compute_run_efficiency  # noqa: PLC0415

    conn = get_conn()
    try:
        run_row = conn.execute(
            "SELECT * FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if not run_row:
            raise HTTPException(status_code=404, detail="Run not found")

        pr_rows = conn.execute(
            "SELECT * FROM pr_runs WHERE run_id = ? ORDER BY pr_number ASC",
            (run_id,),
        ).fetchall()

        pr_list = _rows_to_list(pr_rows)

        # Outcome metrics
        counts: dict[str, int] = {"success": 0, "redflag": 0, "blocked": 0, "unknown": 0}
        cost_success = 0.0
        cost_failed  = 0.0
        for pr in pr_list:
            st = pr.get("status") or "unknown"
            counts[st] = counts.get(st, 0) + 1
            c = pr.get("notional_cost") or 0.0
            if st == "success":
                cost_success += c
            elif st == "redflag":
                cost_failed += c

        n_success = counts["success"]
        n_failed  = counts["redflag"]
        outcomes = {
            "counts": counts,
            "cost_per_successful_pr": round(cost_success / n_success, 6) if n_success else None,
            "cost_per_failed_pr":     round(cost_failed  / n_failed,  6) if n_failed  else None,
        }

        pr_session_ids = [pr["session_id"] for pr in pr_list if pr.get("session_id")]
        cache_econ = _compute_cache_economics(conn, session_ids=pr_session_ids)

        # FR-008: enrich pr_runs with efficiency outlier flags
        scored_map: dict[int, dict] = {
            s["pr_number"]: s
            for s in compute_run_efficiency(conn, run_id)
        }
        for pr in pr_list:
            scored = scored_map.get(pr["pr_number"], {})
            pr["efficiency_score"] = scored.get("efficiency_score") or pr.get("efficiency_score")
            pr["is_expensive"]    = scored.get("is_expensive", False)
            pr["is_inefficient"]  = scored.get("is_inefficient", False)

        # FR-012: enrich pr_runs with session start/end for timeline visualization
        if pr_session_ids:
            ph = ",".join("?" * len(pr_session_ids))
            sess_rows = conn.execute(
                f"SELECT session_id, start_time, end_time FROM sessions WHERE session_id IN ({ph})",
                pr_session_ids,
            ).fetchall()
            sess_timing: dict[str, dict] = {
                r["session_id"]: {"start_time": r["start_time"], "end_time": r["end_time"]}
                for r in sess_rows
            }
        else:
            sess_timing = {}
        for pr in pr_list:
            sid = pr.get("session_id")
            timing = sess_timing.get(sid, {}) if sid else {}
            pr["session_start_time"] = timing.get("start_time")
            pr["session_end_time"] = timing.get("end_time")

        return {
            "run":     _row_to_dict(run_row),
            "pr_runs": pr_list,
            "outcomes": outcomes,
            "cache_economics": cache_econ,
        }
    finally:
        conn.close()


@app.get("/runs/{run_id}/efficiency")
def get_run_efficiency(run_id: str, persist: bool = Query(False)):
    """
    FR-008 — Efficiency rankings for all PRs in a run.

    Returns PRs ranked best-first (highest efficiency_score first), each with:
      pr_number, efficiency_score (1-10), is_expensive, is_inefficient,
      notional_cost, total_tokens, runtime_minutes, loop_count,
      cache_hit_ratio, review_score, flag_status, status, rationale.

    Also returns outlier summaries (top-3 expensive, bottom-3 inefficient pr_numbers).

    persist=true: writes computed efficiency_score back to pr_runs.efficiency_score.
    Notional values are estimates — advisory only.
    """
    from .efficiency import compute_run_efficiency, populate_efficiency_for_run  # noqa: PLC0415

    conn = get_conn()
    try:
        run_row = conn.execute(
            "SELECT run_id FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if not run_row:
            raise HTTPException(status_code=404, detail="Run not found")

        ranked = compute_run_efficiency(conn, run_id)

        if persist:
            populate_efficiency_for_run(conn, run_id)
            conn.commit()

        top_expensive    = [r["pr_number"] for r in ranked if r["is_expensive"]]
        least_efficient  = [r["pr_number"] for r in sorted(ranked, key=lambda r: r["efficiency_score"])
                            if r["is_inefficient"]]

        return {
            "run_id":  run_id,
            "ranked":  ranked,
            "outliers": {
                "top_expensive":   top_expensive,
                "least_efficient": least_efficient,
            },
            "note": "Efficiency scores are 1–10 (higher is better). Notional values are estimates — advisory only.",
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Run budget status (FR-006/FR-011, PR7)
# ---------------------------------------------------------------------------

@app.get("/runs/{run_id}/budget-status")
def get_run_budget_status(
    run_id: str,
    cap_dollars: Optional[float] = Query(None),
    write_report: bool = Query(False),
):
    """
    FR-006/FR-011 — Budget status for an orchestration run.

    Returns: pct_used, warn (>=75%), stop (>=100%), over_budget,
    crossing_pr_number (first PR crossing warn threshold), cap_dollars,
    current_spend, stop_report_path.

    cap_dollars: override the budget cap; if omitted, uses the matching
    automation_run budget rule (if any).

    write_report: when true and warn/stop is triggered, writes a machine-readable
    stop report to .orchestrator/outputs/.

    ClaudeTokenAdvisor advises only — it cannot stop a live run.
    Notional spend values are estimates.
    """
    from .budgets import evaluate_run_budget  # noqa: PLC0415
    from .config import REPO_ROOT  # noqa: PLC0415

    conn = get_conn()
    try:
        run_row = conn.execute(
            "SELECT run_id FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if not run_row:
            raise HTTPException(status_code=404, detail="Run not found")

        orch_dir = (REPO_ROOT / ".orchestrator" / "outputs") if write_report else None

        result = evaluate_run_budget(
            conn, run_id, cap_dollars=cap_dollars, orchestrator_dir=orch_dir
        )
        return result
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Per-run model recommendations (FR-013, PR9)
# ---------------------------------------------------------------------------

@app.get("/runs/{run_id}/model-recommendations")
def get_run_model_recommendations_route(run_id: str):
    """
    FR-013 — Per-PR model recommendation rollup for an orchestration run.

    For each pr_run returns: pr_number, task_type, recommended_model,
    actual_model, has_mismatch, potential_savings_usd.

    Run-level potential_savings_usd is the sum across all mismatched PRs.
    Savings are estimated from pricing.json rates applied to actual token counts.

    Advisory only — ClaudeTokenAdvisor cannot enforce model choice.
    All notional cost values are estimates.
    """
    from .model_rec import get_run_model_recommendations  # noqa: PLC0415

    conn = get_conn()
    try:
        run_row = conn.execute(
            "SELECT run_id FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if not run_row:
            raise HTTPException(status_code=404, detail="Run not found")

        result = get_run_model_recommendations(conn, run_id)
        return {
            "run_id": run_id,
            **result,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Cache economics (FR-007, PR4)
# ---------------------------------------------------------------------------

def _compute_cache_economics(conn, session_ids=None) -> dict:
    """Aggregate cache token counts and compute hit ratio / overhead cost."""
    from .pricing import _rates  # noqa: PLC0415

    if session_ids is not None:
        if not session_ids:
            return {
                "cache_read_tokens": 0,
                "cache_write_5m_tokens": 0,
                "cache_write_1h_tokens": 0,
                "total_input_tokens": 0,
                "cache_hit_ratio": 0.0,
                "session_count": 0,
                "fresh_session_count": 0,
                "fresh_session_overhead_cost": 0.0,
                "estimated_cache_write_cost": 0.0,
            }
        ph = ",".join("?" * len(session_ids))
        where_join = ""
        where_clause = f"p.session_id IN ({ph})"
        params: list = list(session_ids)
    else:
        where_join = "JOIN sessions s ON s.session_id = p.session_id"
        where_clause = "s.is_lifecycle = 0"
        params = []

    total_row = conn.execute(
        f"""
        SELECT
            COALESCE(SUM(p.total_cache_read_tokens), 0)      AS cache_read,
            COALESCE(SUM(p.total_cache_write_5m_tokens), 0)  AS cw5,
            COALESCE(SUM(p.total_cache_write_1h_tokens), 0)  AS cw1,
            COALESCE(SUM(p.total_input_tokens), 0)           AS input_tok,
            COUNT(DISTINCT p.session_id)                      AS sess_count
        FROM prompts p {where_join}
        WHERE {where_clause}
        """,
        params,
    ).fetchone()

    cache_read   = total_row["cache_read"]
    cw5          = total_row["cw5"]
    cw1          = total_row["cw1"]
    total_input  = total_row["input_tok"]
    session_count = total_row["sess_count"]

    denom = total_input + cache_read
    cache_hit_ratio = round(cache_read / denom, 4) if denom > 0 else 0.0

    rates = _rates()

    model_rows = conn.execute(
        f"""
        SELECT p.model,
               COALESCE(SUM(p.total_cache_write_5m_tokens), 0) AS cw5,
               COALESCE(SUM(p.total_cache_write_1h_tokens), 0) AS cw1
        FROM prompts p {where_join}
        WHERE {where_clause}
        GROUP BY p.model
        """,
        params,
    ).fetchall()

    estimated_cache_write_cost = 0.0
    for r in model_rows:
        m = r["model"]
        if m and m in rates:
            mr = rates[m]
            estimated_cache_write_cost += (
                r["cw5"] * mr.get("cache_write_5m", 0)
                + r["cw1"] * mr.get("cache_write_1h", 0)
            ) / 1_000_000

    # Fresh sessions: sessions with zero cache reads (no cache benefit)
    fresh_sess_rows = conn.execute(
        f"""
        SELECT p.session_id
        FROM prompts p {where_join}
        WHERE {where_clause}
        GROUP BY p.session_id
        HAVING SUM(p.total_cache_read_tokens) = 0
        """,
        params,
    ).fetchall()

    fresh_ids = [r["session_id"] for r in fresh_sess_rows]
    fresh_session_count = len(fresh_ids)
    fresh_session_overhead_cost = 0.0

    if fresh_ids:
        fresh_ph = ",".join("?" * len(fresh_ids))
        fresh_rows = conn.execute(
            f"""
            SELECT p.model,
                   COALESCE(SUM(p.total_cache_write_5m_tokens), 0) AS cw5,
                   COALESCE(SUM(p.total_cache_write_1h_tokens), 0) AS cw1
            FROM prompts p
            WHERE p.session_id IN ({fresh_ph})
            GROUP BY p.model
            """,
            fresh_ids,
        ).fetchall()
        for r in fresh_rows:
            m = r["model"]
            if m and m in rates:
                mr = rates[m]
                fresh_session_overhead_cost += (
                    r["cw5"] * mr.get("cache_write_5m", 0)
                    + r["cw1"] * mr.get("cache_write_1h", 0)
                ) / 1_000_000

    return {
        "cache_read_tokens":           cache_read,
        "cache_write_5m_tokens":       cw5,
        "cache_write_1h_tokens":       cw1,
        "total_input_tokens":          total_input,
        "cache_hit_ratio":             cache_hit_ratio,
        "session_count":               session_count,
        "fresh_session_count":         fresh_session_count,
        "fresh_session_overhead_cost": round(fresh_session_overhead_cost, 6),
        "estimated_cache_write_cost":  round(estimated_cache_write_cost, 6),
    }


@app.get("/cache-economics")
def get_cache_economics(emit_recommendations: bool = Query(True)):
    """
    FR-007 — Global cache economics aggregates (non-lifecycle sessions).

    Returns cache_read_tokens, cache_write_5m/1h_tokens, cache_hit_ratio
    (cache_read / (input + cache_read)), fresh_session_count, and
    fresh_session_overhead_cost (notional cost of cache writes in sessions
    that had no cache hits). Reuses pricing.compute_turn_cost rates.
    """
    from .advisor import rule_cache_economics, save_recommendation  # noqa: PLC0415

    conn = get_conn()
    try:
        econ = _compute_cache_economics(conn)

        if emit_recommendations:
            rec = rule_cache_economics(
                cache_hit_ratio=econ["cache_hit_ratio"],
                fresh_session_count=econ["fresh_session_count"],
                fresh_session_overhead_cost=econ["fresh_session_overhead_cost"],
            )
            if rec:
                save_recommendation(conn, rec)
                conn.commit()

        return {
            **econ,
            "note": (
                "cache_hit_ratio = cache_read / (input + cache_read). "
                "Notional only — advisory."
            ),
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Boilerplate deduplication advisor (FR-014, PR10)
# ---------------------------------------------------------------------------

@app.get("/advisor/boilerplate")
def get_boilerplate(
    min_occurrences: int = Query(2, ge=2),
    emit_recommendation: bool = Query(True),
):
    """
    FR-014 — Detect repeated boilerplate sections across prompts.

    Returns sections ranked by estimated_saving_tokens DESC, each with:
      hash, occurrences, repeated_token_count, sample_text,
      move_to (suggested target: CLAUDE.md / plan.md / shared prompt prefix),
      estimated_saving_tokens, estimated_saving_usd.

    When emit_recommendation=true (default): persists an info-level feed
    recommendation if the total saving is ≥ 200 tokens.

    All cost values are notional estimates — advisory only.
    """
    from .dedup import find_repeated_sections  # noqa: PLC0415
    from .advisor import rule_boilerplate_savings, save_recommendation  # noqa: PLC0415

    conn = get_conn()
    try:
        sections = find_repeated_sections(conn, min_occurrences=min_occurrences)
        total_saving_tokens = sum(s["estimated_saving_tokens"] for s in sections)
        total_saving_usd = round(sum(s["estimated_saving_usd"] for s in sections), 6)

        if emit_recommendation:
            rec = rule_boilerplate_savings(
                top_sections=sections,
                total_saving_tokens=total_saving_tokens,
                total_saving_usd=total_saving_usd,
            )
            if rec:
                save_recommendation(conn, rec)
                conn.commit()

        return {
            "sections": sections,
            "count": len(sections),
            "total_estimated_saving_tokens": total_saving_tokens,
            "total_estimated_saving_usd": total_saving_usd,
            "note": "Notional estimates only — advisory. Move shared sections to reduce repeated token cost.",
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Failure reporting (FR-015, PR12)
# ---------------------------------------------------------------------------

@app.get("/runs/{run_id}/failures")
def get_run_failures_route(run_id: str):
    """
    FR-015 — Redflag-first failure report for an orchestration run.

    Returns all failed (redflag/blocked) pr_runs ordered redflag-first, each with:
      pr_number, flag_status, status, one_line_reason, recommended_action,
      session_id (link to session/prompts), pr_run_id.

    run_summary.redflags lists every red-flag pr_number in the run.
    Reads redflag file bodies from .orchestrator/flags/ at the repo root.
    Advisory only — notional values are estimates.
    """
    from .failures import get_run_failures  # noqa: PLC0415

    conn = get_conn()
    try:
        run_row = conn.execute(
            "SELECT run_id FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if not run_row:
            raise HTTPException(status_code=404, detail="Run not found")

        return get_run_failures(conn, run_id)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Real API Usage & Cost Estimate (PR13 / issue #1)
# ---------------------------------------------------------------------------

@app.get("/api/usage")
def get_api_usage():
    """
    PR13 — Actual API spend from real review calls logged in api_usage.

    Returns:
      over_time: daily buckets {date, total_cost_usd, total_tokens, calls}
      by_model:  per-model {model, total_cost_usd, total_tokens, calls}
      totals:    {total_cost_usd, total_tokens, calls}
    All values come from real Anthropic API calls — not notional estimates.
    """
    conn = get_conn()
    try:
        over_time_rows = conn.execute(
            """
            SELECT DATE(timestamp) AS date,
                   COALESCE(SUM(cost_usd), 0.0) AS total_cost_usd,
                   COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens + cache_creation_tokens), 0) AS total_tokens,
                   COUNT(*) AS calls
            FROM api_usage
            GROUP BY DATE(timestamp)
            ORDER BY date ASC
            """
        ).fetchall()

        by_model_rows = conn.execute(
            """
            SELECT model,
                   COALESCE(SUM(cost_usd), 0.0) AS total_cost_usd,
                   COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens + cache_creation_tokens), 0) AS total_tokens,
                   COUNT(*) AS calls
            FROM api_usage
            GROUP BY model
            ORDER BY total_cost_usd DESC
            """
        ).fetchall()

        totals_row = conn.execute(
            """
            SELECT COALESCE(SUM(cost_usd), 0.0) AS total_cost_usd,
                   COALESCE(SUM(input_tokens + output_tokens + cache_read_tokens + cache_creation_tokens), 0) AS total_tokens,
                   COUNT(*) AS calls
            FROM api_usage
            """
        ).fetchone()

        return {
            "over_time": _rows_to_list(over_time_rows),
            "by_model":  _rows_to_list(by_model_rows),
            "totals":    _row_to_dict(totals_row) if totals_row else {"total_cost_usd": 0.0, "total_tokens": 0, "calls": 0},
            "note": "Real Anthropic API spend from on-demand review calls only.",
        }
    finally:
        conn.close()


@app.get("/api/cost-estimate")
def get_cost_estimate(
    window_days: int = Query(30, ge=1, le=365),
    review: bool = Query(False),
):
    """
    PR13 — Cost estimate from transcript tokens × real pricing.json rates.

    Returns:
      basis: {window_days, total_tokens, total_cost_usd, daily_avg_cost_usd}
      projection: {daily_usd, weekly_usd, monthly_usd}
      by_model:   per-model {model, tokens, cost_usd}
      by_workspace: per-repo {repo, tokens, cost_usd}
      ai_narrative: plain-English summary when review=true and API key configured;
                    null otherwise (never raises).
    All values are notional estimates.
    """
    from .pricing import compute_turn_cost, _rates  # noqa: PLC0415
    import json as _json  # noqa: PLC0415

    conn = get_conn()
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=window_days)).isoformat()
        rates = _rates()

        # Per-model token totals from transcript prompts
        model_rows = conn.execute(
            """
            SELECT p.model,
                   COALESCE(SUM(p.total_input_tokens), 0)            AS input_tok,
                   COALESCE(SUM(p.total_output_tokens), 0)           AS output_tok,
                   COALESCE(SUM(p.total_cache_read_tokens), 0)       AS cr_tok,
                   COALESCE(SUM(p.total_cache_write_5m_tokens), 0)   AS cw5_tok,
                   COALESCE(SUM(p.total_cache_write_1h_tokens), 0)   AS cw1_tok
            FROM prompts p
            JOIN sessions s ON s.session_id = p.session_id
            WHERE p.timestamp >= ? AND s.is_lifecycle = 0 AND p.model IS NOT NULL
            GROUP BY p.model
            ORDER BY input_tok + output_tok DESC
            """,
            (cutoff,),
        ).fetchall()

        by_model = []
        total_cost = 0.0
        total_tokens = 0
        for r in model_rows:
            m = r["model"]
            inp = r["input_tok"]
            out = r["output_tok"]
            cr  = r["cr_tok"]
            cw5 = r["cw5_tok"]
            cw1 = r["cw1_tok"]
            tok = inp + out + cr + cw5 + cw1
            cost = compute_turn_cost(
                model=m,
                input_tokens=inp,
                output_tokens=out,
                cache_read_input_tokens=cr,
                ephemeral_5m_input_tokens=cw5,
                ephemeral_1h_input_tokens=cw1,
            ) or 0.0
            total_tokens += tok
            total_cost   += cost
            by_model.append({"model": m, "tokens": tok, "cost_usd": round(cost, 6)})

        # Per-workspace (repo_name from events)
        repo_rows = conn.execute(
            """
            SELECT e.repo_name AS repo,
                   COALESCE(SUM(e.input_tokens + e.output_tokens +
                       e.cache_read_input_tokens + e.cache_write_5m_tokens +
                       e.cache_write_1h_tokens), 0) AS tokens,
                   COALESCE(SUM(e.notional_cost), 0.0) AS cost_usd
            FROM events e
            JOIN sessions s ON s.session_id = e.session_id
            WHERE e.timestamp >= ?
              AND s.is_lifecycle = 0
              AND e.event_type = 'assistant'
              AND e.repo_name IS NOT NULL
            GROUP BY e.repo_name
            ORDER BY tokens DESC
            """,
            (cutoff,),
        ).fetchall()
        by_workspace = [dict(r) for r in repo_rows]

        daily_avg = total_cost / window_days if window_days else 0.0
        projection = {
            "daily_usd":   round(daily_avg, 6),
            "weekly_usd":  round(daily_avg * 7, 6),
            "monthly_usd": round(daily_avg * 30, 6),
        }

        ai_narrative = None
        if review:
            try:
                from .reviewer import _get_client  # noqa: PLC0415
                cl = _get_client()
                summary_text = (
                    f"Over the last {window_days} days, transcript tokens totalled "
                    f"{total_tokens:,} across {len(by_model)} model(s), "
                    f"estimated notional cost ${total_cost:.4f}. "
                    f"Daily average ${daily_avg:.4f}, projected monthly ${projection['monthly_usd']:.4f}. "
                    f"Top models: {', '.join(b['model'] for b in by_model[:3])}. "
                    f"Top workspaces: {', '.join(b['repo'] for b in by_workspace[:3])}."
                )
                resp = cl.messages.create(
                    model="claude-haiku-4-5",
                    max_tokens=256,
                    messages=[{
                        "role": "user",
                        "content": (
                            f"Summarize this Claude Code cost data in 2-3 sentences "
                            f"with one specific optimization tip:\n{summary_text}"
                        ),
                    }],
                )
                ai_narrative = resp.content[0].text if resp.content else None
            except Exception as _ai_err:  # noqa: BLE001
                logger.warning("Cost-estimate AI narrative failed (non-fatal): %s", _ai_err)
                ai_narrative = None

        return {
            "basis": {
                "window_days":        window_days,
                "total_tokens":       total_tokens,
                "total_cost_usd":     round(total_cost, 6),
                "daily_avg_cost_usd": round(daily_avg, 6),
            },
            "projection":    projection,
            "by_model":      by_model,
            "by_workspace":  by_workspace,
            "ai_narrative":  ai_narrative,
            "note": "Notional estimates from transcript tokens × pricing.json rates.",
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Routes: Draft prompt scorer (PR14 / issue #17)
# ---------------------------------------------------------------------------

class ScoreDraftRequest(BaseModel):
    prompt_text: str
    model: Optional[str] = None  # sonnet | opus | haiku; defaults to sonnet


@app.post("/score-draft")
def score_draft(body: ScoreDraftRequest):
    """
    PR14 — Score a draft prompt before running it.

    Always runs deterministic checks from promptcheck.score_quality (no API key
    required). When an API key is configured, also calls the AI reviewer rubric
    on the pasted text and returns an ai_review block.

    The text is never persisted to the database.
    Secrets are redacted via redact.py before any external call.

    Returns:
      deterministic_score: int 0-10
      checks:              dict[str, bool]
      suggestions:         list[str]  (deterministic rewrite hints)
      ai_review:           {score, verdict, issues, rewrite_suggestions} | null
      suggested_rewrite:   str | null  (first AI rewrite suggestion, or first
                           deterministic suggestion when no AI key)
      note:                advisory disclaimer
    """
    from .promptcheck import score_quality  # noqa: PLC0415
    from .redact import redact_secrets  # noqa: PLC0415
    from .reviewer import score_draft_text, MODEL_SONNET, MODEL_OPUS, MODEL_HAIKU, VALID_MODELS  # noqa: PLC0415

    raw_text = body.prompt_text or ""
    if not raw_text.strip():
        raise HTTPException(status_code=422, detail="prompt_text must not be empty")

    # Deterministic checks — always, no API key needed, no redaction needed
    det = score_quality(raw_text)

    # Redact before any external call
    redacted_text = redact_secrets(raw_text) or raw_text

    # AI review — only when key is configured
    review_model = body.model if body.model in VALID_MODELS else MODEL_SONNET
    ai_review = None
    if settings.has_api_key():
        ai_result, ai_err = score_draft_text(redacted_text, review_model=review_model)
        if ai_result:
            ai_review = {
                "score":               ai_result.get("score"),
                "verdict":             ai_result.get("verdict"),
                "issues":              ai_result.get("issues", []),
                "rewrite_suggestions": ai_result.get("rewrite_suggestions", []),
                "claude_code_tips":    ai_result.get("claude_code_tips", []),
            }
        else:
            logger.warning("score_draft AI call failed (non-fatal): %s", ai_err)

    # Single consolidated rewrite field: prefer AI's first suggestion
    suggested_rewrite: Optional[str] = None
    if ai_review and ai_review.get("rewrite_suggestions"):
        suggested_rewrite = ai_review["rewrite_suggestions"][0]
    elif det["suggestions"]:
        suggested_rewrite = det["suggestions"][0]

    return {
        "deterministic_score": det["score"],
        "checks":              det["checks"],
        "suggestions":         det["suggestions"],
        "ai_review":           ai_review,
        "suggested_rewrite":   suggested_rewrite,
        "note": (
            "Scores are advisory only. "
            "AI review requires ANTHROPIC_API_KEY; omitted when key is absent."
        ),
    }


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@app.get("/health")
def health():
    return {"status": "ok"}
