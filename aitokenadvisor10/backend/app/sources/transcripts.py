"""
Source C — local Claude Code transcript parsing.

Walks CLAUDE_DATA_DIR/projects/**/*.jsonl, extracts per-assistant-turn token
usage, and stores it for per-prompt / per-session drill-down. Append-aware:
tracks file offsets so re-ingest only reads new lines.

This is the fallback/drill-down source. It does NOT produce authoritative cost
or caps — use source A for that. Cost here is notional (pricing.py).
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from .. import db
from ..config import settings
from ..pricing import estimate_cost

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _project_from_path(p: Path, root: Path) -> str:
    try:
        rel = p.relative_to(root)
        return rel.parts[0] if rel.parts else p.parent.name
    except ValueError:
        return p.parent.name


def parse_line(line: str) -> dict | None:
    """Parse one JSONL line into an event dict, or None to skip."""
    line = line.strip()
    if not line:
        return None
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        return None

    if obj.get("type") != "assistant":
        return None  # only assistant turns carry usage

    uuid_ = obj.get("uuid") or obj.get("requestId")
    if not uuid_:
        return None

    message = obj.get("message") or {}
    usage = message.get("usage") or {}
    cache_creation = usage.get("cache_creation") or {}
    model = message.get("model")

    input_tokens = int(usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)
    cache_read = int(usage.get("cache_read_input_tokens") or 0)
    cache_5m = int(cache_creation.get("ephemeral_5m_input_tokens") or 0)
    cache_1h = int(cache_creation.get("ephemeral_1h_input_tokens") or 0)

    notional = estimate_cost(
        model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read,
        cache_write_5m_tokens=cache_5m,
        cache_write_1h_tokens=cache_1h,
    )

    return {
        "uuid": uuid_,
        "session_id": obj.get("sessionId", ""),
        "timestamp": obj.get("timestamp", ""),
        "model": model,
        "is_sidechain": 1 if obj.get("isSidechain") else 0,
        "cwd": obj.get("cwd"),
        "git_branch": obj.get("gitBranch"),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read,
        "cache_write_5m_tokens": cache_5m,
        "cache_write_1h_tokens": cache_1h,
        "notional_cost": notional,
    }


def _iter_files(projects_dir: Path):
    if not projects_dir.exists():
        logger.warning("Projects dir not found: %s", projects_dir)
        return
    for root, _dirs, files in os.walk(projects_dir):
        for fname in files:
            if fname.endswith(".jsonl"):
                yield Path(root) / fname


def _get_offset(conn, path: str) -> tuple[int, float | None]:
    row = conn.execute(
        "SELECT last_offset, last_mtime FROM ingest_state WHERE file_path=?",
        (path,),
    ).fetchone()
    if row:
        return int(row["last_offset"] or 0), row["last_mtime"]
    return 0, None


def import_all() -> dict:
    """Parse all transcripts (append-aware). Returns a summary."""
    root = Path(settings.claude_data_dir)
    projects_dir = root / "projects"
    run_id = db.start_run("transcripts", _now_iso())
    imported_at = _now_iso()
    total = 0
    files = 0
    try:
        for fpath in _iter_files(projects_dir):
            files += 1
            try:
                mtime = fpath.stat().st_mtime
            except OSError:
                continue
            project = _project_from_path(fpath, projects_dir)
            with db.conn_ctx() as conn:
                last_offset, last_mtime = _get_offset(conn, str(fpath))
                if last_mtime is not None and mtime == last_mtime and last_offset > 0:
                    continue
                events = []
                try:
                    with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                        f.seek(last_offset)
                        for line in f:
                            ev = parse_line(line)
                            if ev:
                                ev["project"] = project
                                events.append(ev)
                        new_offset = f.tell()
                except OSError:
                    continue
                for ev in events:
                    conn.execute(
                        """
                        INSERT INTO transcript_events
                          (uuid, session_id, project, timestamp, model, is_sidechain,
                           cwd, git_branch, input_tokens, output_tokens,
                           cache_read_tokens, cache_write_5m_tokens,
                           cache_write_1h_tokens, notional_cost, imported_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(uuid) DO NOTHING
                        """,
                        (
                            ev["uuid"], ev["session_id"], ev["project"], ev["timestamp"],
                            ev["model"], ev["is_sidechain"], ev["cwd"], ev["git_branch"],
                            ev["input_tokens"], ev["output_tokens"], ev["cache_read_tokens"],
                            ev["cache_write_5m_tokens"], ev["cache_write_1h_tokens"],
                            ev["notional_cost"], imported_at,
                        ),
                    )
                    total += 1
                conn.execute(
                    "INSERT INTO ingest_state(file_path, last_offset, last_mtime) "
                    "VALUES(?, ?, ?) ON CONFLICT(file_path) DO UPDATE SET "
                    "last_offset=excluded.last_offset, last_mtime=excluded.last_mtime",
                    (str(fpath), new_offset, mtime),
                )
        db.finish_run(run_id, _now_iso(), "ok", total, f"files={files} events={total}")
        return {"ok": True, "files": files, "events": total}
    except Exception as e:  # noqa: BLE001
        db.finish_run(run_id, _now_iso(), "error", total, str(e))
        return {"ok": False, "error": str(e)}
