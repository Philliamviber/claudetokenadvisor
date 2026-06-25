"""
Source B — Claude Code OpenTelemetry, via the bundled collector.

Claude Code exports OTLP metrics (`claude_code.token.usage`,
`claude_code.cost.usage`, `claude_code.session.count`, ...) when run with
CLAUDE_CODE_ENABLE_TELEMETRY=1. The bundled otel-collector receives those and
re-exposes them in Prometheus text format. We scrape that endpoint and snapshot
every `claude_code_*` series.

Through the Prometheus exporter, metric names are sanitized (dots -> underscores)
and counters gain a `_total` suffix, e.g. `claude_code_token_usage_total`.
We keep raw snapshots; the API layer computes deltas / latest values.
"""
from __future__ import annotations

from datetime import datetime, timezone

import httpx

from .. import db
from ..config import settings

METRIC_PREFIX = "claude_code"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_prometheus(text: str, prefix: str = METRIC_PREFIX) -> list[dict]:
    """
    Minimal Prometheus text-format parser. Returns rows for series whose name
    starts with `prefix`. Each row: {metric_name, labels (dict), value (float)}.
    """
    rows: list[dict] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # split "<name>{labels}" or "<name>" from the trailing value
        if "{" in line:
            name, rest = line.split("{", 1)
            labels_str, _, value_str = rest.rpartition("}")
            value_str = value_str.strip()
        else:
            parts = line.rsplit(" ", 1)
            if len(parts) != 2:
                continue
            name, value_str = parts
            labels_str = ""
        name = name.strip()
        if not name.startswith(prefix):
            continue
        try:
            value = float(value_str.split()[0])
        except (ValueError, IndexError):
            continue
        rows.append(
            {"metric_name": name, "labels": _parse_labels(labels_str), "value": value}
        )
    return rows


def _parse_labels(labels_str: str) -> dict:
    labels: dict[str, str] = {}
    if not labels_str:
        return labels
    # labels are comma-separated key="value"; values may contain commas/escapes
    i = 0
    n = len(labels_str)
    while i < n:
        eq = labels_str.find("=", i)
        if eq == -1:
            break
        key = labels_str[i:eq].strip()
        # value is quoted
        q1 = labels_str.find('"', eq)
        if q1 == -1:
            break
        j = q1 + 1
        buf = []
        while j < n:
            c = labels_str[j]
            if c == "\\" and j + 1 < n:
                buf.append(labels_str[j + 1])
                j += 2
                continue
            if c == '"':
                break
            buf.append(c)
            j += 1
        labels[key] = "".join(buf)
        # advance past closing quote and optional comma
        i = j + 1
        while i < n and labels_str[i] in ', ':
            i += 1
    return labels


def import_all() -> dict:
    """Scrape the collector's Prometheus endpoint and snapshot claude_code_* series."""
    import json

    run_id = db.start_run("otel", _now_iso())
    scraped_at = _now_iso()
    try:
        resp = httpx.get(settings.otel_prometheus_url, timeout=15.0)
        resp.raise_for_status()
        rows = parse_prometheus(resp.text)
        with db.conn_ctx() as conn:
            for r in rows:
                conn.execute(
                    "INSERT INTO otel_metrics(scraped_at, metric_name, labels_json, value) "
                    "VALUES(?, ?, ?, ?)",
                    (scraped_at, r["metric_name"], json.dumps(r["labels"]), r["value"]),
                )
        db.finish_run(run_id, _now_iso(), "ok", len(rows), f"series={len(rows)}")
        return {"ok": True, "series": len(rows)}
    except httpx.HTTPError as e:
        msg = f"scrape failed ({settings.otel_prometheus_url}): {e}"
        db.finish_run(run_id, _now_iso(), "error", 0, msg)
        return {"ok": False, "error": msg}
    except Exception as e:  # noqa: BLE001
        db.finish_run(run_id, _now_iso(), "error", 0, str(e))
        return {"ok": False, "error": str(e)}
