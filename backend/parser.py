"""
Walk CLAUDE_DATA_DIR/projects/**/*.jsonl (including subagents/agent-*.jsonl).
Parse line-by-line, skip malformed lines gracefully.
Append-aware: tracks file offsets in ingest_state table.
"""
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Iterator
from .config import settings
from .pricing import compute_turn_cost_from_usage
from .db import get_conn, init_db, upsert_event, get_ingest_state, set_ingest_state, reset_ingest_state
from .redact import redact_secrets

logger = logging.getLogger(__name__)

MAX_USER_TEXT = 10_000  # chars to store in DB (privacy: truncate, don't skip)


def _extract_repo_name(cwd: str | None) -> str | None:
    """Return the last path segment of cwd (handles both Unix and Windows paths)."""
    if not cwd:
        return None
    # Normalise to forward slashes so PurePosixPath works on Windows paths too
    name = PurePosixPath(cwd.replace("\\", "/")).name
    return name or None


def _normalize_timestamp(ts: str) -> str:
    """Return any ISO-8601 UTC timestamp as 'YYYY-MM-DDTHH:MM:SS.ffffff+00:00'.

    Canonicalises Z suffix, +00:00 offset, and varying fractional-second digits so
    that lexicographic string comparison equals chronological order everywhere.
    Returns the original string unchanged if parsing fails.
    """
    if not ts:
        return ts
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt.strftime('%Y-%m-%dT%H:%M:%S.%f+00:00')
    except ValueError:
        return ts


def _extract_user_text(content) -> str:
    """Extract text from a user message content (str or block array)."""
    if isinstance(content, str):
        return content[:MAX_USER_TEXT]
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(block.get("text", ""))
                elif block.get("type") == "tool_result":
                    # skip tool results for privacy brevity
                    pass
        return "\n".join(parts)[:MAX_USER_TEXT]
    return ""


def _parse_line(line: str, file_path: str) -> dict | None:
    """Parse one JSONL line into a normalized event dict. Returns None on skip."""
    line = line.strip()
    if not line:
        return None
    try:
        obj = json.loads(line)
    except json.JSONDecodeError as e:
        logger.debug("Malformed JSON in %s: %s", file_path, e)
        return None

    event_type = obj.get("type", "")
    if event_type not in ("user", "assistant", "system", "summary"):
        return None

    uuid_ = obj.get("uuid") or obj.get("requestId")
    if not uuid_:
        # generate a synthetic key from file+offset (approximate; not ideal)
        return None

    message = obj.get("message") or {}
    usage = message.get("usage") or {}
    cache_creation = usage.get("cache_creation") or {}

    model = message.get("model")
    input_tokens = usage.get("input_tokens", 0) or 0
    output_tokens = usage.get("output_tokens", 0) or 0
    cache_read = usage.get("cache_read_input_tokens", 0) or 0
    cache_5m = cache_creation.get("ephemeral_5m_input_tokens", 0) or 0
    cache_1h = cache_creation.get("ephemeral_1h_input_tokens", 0) or 0

    notional_cost = None
    if model and event_type == "assistant":
        notional_cost = compute_turn_cost_from_usage(model, usage)

    # context_tokens_estimate: tokens the model actually processed this turn.
    # Formula (locked in plan §1): input + cache_read + cache_creation (5m + 1h).
    # Only meaningful for assistant turns; NULL for user/system/summary.
    context_tokens_estimate = None
    if event_type == "assistant":
        context_tokens_estimate = input_tokens + cache_read + cache_5m + cache_1h

    cwd = obj.get("cwd")
    user_text = None
    if event_type == "user":
        content = message.get("content")
        if content:
            user_text = redact_secrets(_extract_user_text(content))

    return {
        "uuid": uuid_,
        "request_id": obj.get("requestId"),
        "session_id": obj.get("sessionId", ""),
        "file_path": file_path,
        "event_type": event_type,
        "model": model,
        "timestamp": _normalize_timestamp(obj.get("timestamp", "")),
        "is_sidechain": 1 if obj.get("isSidechain") else 0,
        "cwd": cwd,
        "git_branch": obj.get("gitBranch"),
        "version": obj.get("version"),
        "entrypoint": obj.get("entrypoint"),
        "user_type": obj.get("userType"),
        "parent_uuid": obj.get("parentUuid"),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_input_tokens": cache_read,
        "cache_write_5m_tokens": cache_5m,
        "cache_write_1h_tokens": cache_1h,
        "notional_cost": notional_cost,
        "repo_name": _extract_repo_name(cwd),
        "context_tokens_estimate": context_tokens_estimate,
        "user_text": user_text,
        "raw_json": None,  # PR6: stop storing raw transcript lines (data minimization)
    }


def _iter_jsonl_files(projects_dir: Path) -> Iterator[Path]:
    """Yield all .jsonl files under projects_dir, including subagent files."""
    if not projects_dir.exists():
        logger.warning("Projects directory not found: %s", projects_dir)
        return
    for root, dirs, files in os.walk(projects_dir):
        # skip hidden dirs except we want everything
        for fname in files:
            if fname.endswith(".jsonl"):
                yield Path(root) / fname


def parse_file(file_path: Path, conn) -> list[dict]:
    """
    Parse a single JSONL file (append-aware).
    Returns list of newly parsed event dicts.
    """
    fpath_str = str(file_path)
    try:
        mtime = file_path.stat().st_mtime
    except OSError:
        return []

    last_offset, last_mtime = get_ingest_state(conn, fpath_str)

    # If file hasn't changed and we've already parsed it fully, skip
    # (mtime change means new lines may have been appended)
    if last_mtime is not None and mtime == last_mtime and last_offset > 0:
        return []

    events = []
    # Only advance the offset past newline-terminated lines so a partial write
    # at EOF is re-read on the next ingest once the line is completed (BUG-4).
    last_complete_pos = last_offset
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            f.seek(last_offset)
            while True:
                line = f.readline()
                if not line:
                    break
                if line.endswith('\n'):
                    parsed = _parse_line(line, fpath_str)
                    if parsed:
                        events.append(parsed)
                    last_complete_pos = f.tell()
                # partial line (no trailing \n): leave last_complete_pos unchanged
    except OSError as e:
        logger.error("Cannot read %s: %s", file_path, e)
        return []

    new_offset = last_complete_pos

    if new_offset > last_offset:
        for ev in events:
            try:
                upsert_event(conn, ev)
            except Exception as e:
                logger.warning("Failed to upsert event %s: %s", ev.get("uuid"), e)
        set_ingest_state(conn, fpath_str, new_offset, mtime)
        conn.commit()
        if events:
            logger.info("Parsed %d events from %s", len(events), file_path.name)

    return events


def parse_all(force_reparse: bool = False) -> list[dict]:
    """
    Full scan: walk all JSONL files, parse new lines, return all new events.
    Pass force_reparse=True to reset all ingest offsets and re-read from the
    beginning of every file (BUG-3 force-reparse path).
    """
    init_db()
    conn = get_conn()
    all_events = []
    try:
        if force_reparse:
            reset_ingest_state(conn)
            conn.commit()
            logger.info("Ingest state reset — full re-parse from scratch")
        projects_dir = settings.projects_dir
        files = list(_iter_jsonl_files(projects_dir))
        logger.info("Found %d JSONL files to scan", len(files))
        for fpath in files:
            evs = parse_file(fpath, conn)
            all_events.extend(evs)
        logger.info("Total new events parsed: %d", len(all_events))
    finally:
        conn.close()
    return all_events
