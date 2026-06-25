"""
Source A — Anthropic Usage & Cost Admin API (the authoritative source).

  GET /v1/organizations/usage_report/messages   -> token usage by time bucket
  GET /v1/organizations/cost_report              -> USD cost by day

Auth: Admin API key (sk-ant-admin01-...) in the `x-api-key` header, plus
`anthropic-version: 2023-06-01`. Data appears within ~5 min of a request and
may be polled once per minute.

The parse_* functions are pure (no network, no DB) so they are unit-tested with
synthetic fixtures. The import_* functions do windowing, pagination, and storage.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx

from .. import db
from ..config import settings

USAGE_PATH = "/v1/organizations/usage_report/messages"
COST_PATH = "/v1/organizations/cost_report"
API_VERSION = "2023-06-01"
USER_AGENT = "aitokenadvisor10/0.1 (+https://github.com/philliamviber/claudetokenadvisor)"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _first(d: dict, *keys, default=None):
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


# ── pure parsers ─────────────────────────────────────────────────────────────

def parse_usage_response(payload: dict) -> list[dict]:
    """
    Flatten a usage_report/messages response into row dicts.

    Each time bucket carries a `results` list of grouped token tallies. We read
    token fields defensively because the API exposes several near-synonyms
    (e.g. cache creation may be flat or nested).
    """
    rows: list[dict] = []
    for bucket in payload.get("data", []) or []:
        bstart = _first(bucket, "starting_at", "start_time", "bucket_start")
        bend = _first(bucket, "ending_at", "end_time", "bucket_end")
        results = bucket.get("results") or [bucket]
        for r in results:
            cache_creation = r.get("cache_creation")
            if isinstance(cache_creation, dict):
                cache_creation_tokens = sum(_int(v) for v in cache_creation.values())
            else:
                cache_creation_tokens = _int(
                    _first(r, "cache_creation_tokens", "cache_creation_input_tokens")
                )
            rows.append(
                {
                    "bucket_start": bstart,
                    "bucket_end": bend,
                    "model": _first(r, "model"),
                    "workspace_id": _first(r, "workspace_id"),
                    "api_key_id": _first(r, "api_key_id"),
                    "service_tier": _first(r, "service_tier"),
                    "context_window": _first(r, "context_window"),
                    "uncached_input_tokens": _int(
                        _first(r, "uncached_input_tokens", "input_tokens")
                    ),
                    "cache_read_tokens": _int(
                        _first(r, "cache_read_input_tokens", "cached_input_tokens",
                               "cache_read_tokens")
                    ),
                    "cache_creation_tokens": cache_creation_tokens,
                    "output_tokens": _int(_first(r, "output_tokens")),
                    "server_tool_use_json": json.dumps(r.get("server_tool_use"))
                    if r.get("server_tool_use") else None,
                    "raw_json": json.dumps(r),
                }
            )
    return rows


def parse_cost_response(payload: dict) -> list[dict]:
    """Flatten a cost_report response into row dicts. Amounts are USD cents."""
    rows: list[dict] = []
    for bucket in payload.get("data", []) or []:
        bstart = _first(bucket, "starting_at", "start_time", "bucket_start")
        results = bucket.get("results") or [bucket]
        for r in results:
            amount = _first(r, "amount", "cost", default="0")
            try:
                amount_cents = float(amount)
            except (TypeError, ValueError):
                amount_cents = 0.0
            rows.append(
                {
                    "bucket_start": bstart,
                    "workspace_id": _first(r, "workspace_id"),
                    "description": _first(r, "description"),
                    "model": _first(r, "model"),
                    "cost_type": _first(r, "cost_type", "type"),
                    "currency": _first(r, "currency", default="USD"),
                    "amount_cents": amount_cents,
                    "raw_json": json.dumps(r),
                }
            )
    return rows


# ── network ──────────────────────────────────────────────────────────────────

def _client() -> httpx.Client:
    return httpx.Client(
        base_url=settings.anthropic_base_url,
        headers={
            "x-api-key": settings.anthropic_admin_key,
            "anthropic-version": API_VERSION,
            "User-Agent": USER_AGENT,
        },
        timeout=60.0,
    )


def _paginated(client: httpx.Client, path: str, params: dict) -> list[dict]:
    """Yield every page's parsed payload, following has_more/next_page."""
    payloads: list[dict] = []
    page: str | None = None
    for _ in range(200):  # hard stop against runaway pagination
        q = dict(params)
        if page:
            q["page"] = page
        resp = client.get(path, params=q)
        resp.raise_for_status()
        payload = resp.json()
        payloads.append(payload)
        if payload.get("has_more") and payload.get("next_page"):
            page = payload["next_page"]
        else:
            break
    return payloads


# ── storage ──────────────────────────────────────────────────────────────────

def _store_usage(rows: list[dict]) -> int:
    imported_at = _iso(_now())
    n = 0
    with db.conn_ctx() as conn:
        for r in rows:
            if not r.get("bucket_start"):
                continue
            conn.execute(
                """
                INSERT INTO usage_buckets
                  (bucket_start, bucket_end, bucket_width, model, workspace_id,
                   api_key_id, service_tier, context_window,
                   uncached_input_tokens, cache_read_tokens, cache_creation_tokens,
                   output_tokens, server_tool_use_json, raw_json, imported_at)
                VALUES (?, ?, '1d', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(bucket_start, bucket_width, model, workspace_id,
                            api_key_id, service_tier, context_window)
                DO UPDATE SET
                  uncached_input_tokens=excluded.uncached_input_tokens,
                  cache_read_tokens=excluded.cache_read_tokens,
                  cache_creation_tokens=excluded.cache_creation_tokens,
                  output_tokens=excluded.output_tokens,
                  server_tool_use_json=excluded.server_tool_use_json,
                  raw_json=excluded.raw_json,
                  imported_at=excluded.imported_at
                """,
                (
                    r["bucket_start"], r.get("bucket_end"), r.get("model"),
                    r.get("workspace_id"), r.get("api_key_id"), r.get("service_tier"),
                    r.get("context_window"), r["uncached_input_tokens"],
                    r["cache_read_tokens"], r["cache_creation_tokens"],
                    r["output_tokens"], r.get("server_tool_use_json"),
                    r.get("raw_json"), imported_at,
                ),
            )
            n += 1
    return n


def _store_cost(rows: list[dict]) -> int:
    imported_at = _iso(_now())
    n = 0
    with db.conn_ctx() as conn:
        for r in rows:
            if not r.get("bucket_start"):
                continue
            conn.execute(
                """
                INSERT INTO cost_buckets
                  (bucket_start, bucket_width, workspace_id, description, model,
                   cost_type, currency, amount_cents, raw_json, imported_at)
                VALUES (?, '1d', ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(bucket_start, workspace_id, description, cost_type)
                DO UPDATE SET
                  amount_cents=excluded.amount_cents,
                  model=excluded.model,
                  currency=excluded.currency,
                  raw_json=excluded.raw_json,
                  imported_at=excluded.imported_at
                """,
                (
                    r["bucket_start"], r.get("workspace_id"), r.get("description"),
                    r.get("model"), r.get("cost_type"), r.get("currency", "USD"),
                    r["amount_cents"], r.get("raw_json"), imported_at,
                ),
            )
            n += 1
    return n


# ── orchestration ────────────────────────────────────────────────────────────

def import_all(days: int | None = None) -> dict:
    """Pull usage + cost for the last `days` days and store. Returns a summary."""
    if not settings.admin_enabled:
        return {"ok": False, "error": "ANTHROPIC_ADMIN_KEY not configured"}

    days = days or settings.admin_import_days
    end = _now()
    start = (end - timedelta(days=days)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    run_id = db.start_run("admin_api", _iso(end))
    usage_rows = cost_rows = 0
    try:
        with _client() as client:
            usage_params = {
                "starting_at": _iso(start),
                "ending_at": _iso(end),
                "bucket_width": "1d",
                "group_by[]": ["model", "workspace_id", "service_tier"],
                "limit": 31,
            }
            for payload in _paginated(client, USAGE_PATH, usage_params):
                usage_rows += _store_usage(parse_usage_response(payload))

            cost_params = {
                "starting_at": _iso(start),
                "ending_at": _iso(end),
                "group_by[]": ["workspace_id", "description"],
            }
            for payload in _paginated(client, COST_PATH, cost_params):
                cost_rows += _store_cost(parse_cost_response(payload))

        detail = f"usage_rows={usage_rows} cost_rows={cost_rows}"
        db.finish_run(run_id, _iso(_now()), "ok", usage_rows + cost_rows, detail)
        return {"ok": True, "usage_rows": usage_rows, "cost_rows": cost_rows}
    except httpx.HTTPStatusError as e:
        msg = f"HTTP {e.response.status_code}: {e.response.text[:500]}"
        db.finish_run(run_id, _iso(_now()), "error", usage_rows + cost_rows, msg)
        return {"ok": False, "error": msg}
    except Exception as e:  # noqa: BLE001
        db.finish_run(run_id, _iso(_now()), "error", usage_rows + cost_rows, str(e))
        return {"ok": False, "error": str(e)}
