"""
Walk CLAUDE_DATA_DIR/projects/**/*.jsonl (including subagents/agent-*.jsonl).
Parse line-by-line, skip malformed lines gracefully.
Append-aware: tracks file offsets in ingest_state table.
"""
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Iterator
from .config import settings
from .pricing import compute_turn_cost_from_usage
from .db import (
    get_conn, init_db, upsert_event,
    get_ingest_state, set_ingest_state, reset_ingest_state,
    upsert_command_event, upsert_artifact, update_command_event_error,
)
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


_PATH_RE    = re.compile(r'(?:[A-Za-z]:)?(?:[/\\][^\s/\\,:]+)+')
_LINENUM_RE = re.compile(r'\b\d+:\d+\b')
_NUM_RE     = re.compile(r'\b\d+\b')


def _normalize_error_sig(text: str) -> str:
    """Return a stable, de-duplicatable signature for an error string.

    Strips file paths, line:col refs, and bare numbers so the same logical
    error yields the same sig even when paths or offsets vary.
    """
    if not text:
        return ""
    sig = _PATH_RE.sub('<path>', text.strip())
    sig = _LINENUM_RE.sub('N:N', sig)
    sig = _NUM_RE.sub('N', sig)
    return sig.lower().strip()[:200]


def _extract_tool_uses(obj: dict, event_uuid: str, timestamp: str) -> tuple[list, list]:
    """Extract tool_use blocks from an assistant message.

    Returns (cmd_events_list, artifacts_list).
    Handles Bash (command + redaction), Task (agent_name), Edit/Write (file_path).
    """
    message = obj.get("message") or {}
    content = message.get("content") or []
    if not isinstance(content, list):
        return [], []

    session_id = obj.get("sessionId", "")
    cmd_events: list[dict] = []
    artifacts: list[dict] = []

    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        tool_use_id = block.get("id", "")
        if not tool_use_id:
            continue
        tool_name = block.get("name", "")
        inputs = block.get("input") or {}

        if tool_name == "Bash":
            raw_cmd = inputs.get("command") or ""
            cmd_events.append({
                "event_uuid": event_uuid,
                "session_id": session_id,
                "tool_use_id": tool_use_id,
                "tool_name": tool_name,
                "command": redact_secrets(raw_cmd),
                "agent_name": None,
                "timestamp": timestamp,
            })
        elif tool_name == "Task":
            cmd_events.append({
                "event_uuid": event_uuid,
                "session_id": session_id,
                "tool_use_id": tool_use_id,
                "tool_name": tool_name,
                "command": None,
                "agent_name": inputs.get("subagent_type"),
                "timestamp": timestamp,
            })
        elif tool_name in ("Edit", "Write"):
            fp = inputs.get("file_path", "")
            if fp:
                artifacts.append({
                    "event_uuid": event_uuid,
                    "session_id": session_id,
                    "tool_use_id": tool_use_id,
                    "artifact_type": tool_name.lower(),
                    "file_path": fp,
                    "timestamp": timestamp,
                })

    return cmd_events, artifacts


def _extract_tool_errors(obj: dict) -> list[dict]:
    """Extract error info from tool_result blocks in a user message.

    Returns list of {tool_use_id, error_text, error_sig} for is_error=true results.
    """
    message = obj.get("message") or {}
    content = message.get("content") or []
    if not isinstance(content, list):
        return []

    errors: list[dict] = []
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        if not block.get("is_error"):
            continue
        tool_use_id = block.get("tool_use_id", "")
        if not tool_use_id:
            continue
        err_content = block.get("content", "")
        if isinstance(err_content, list):
            error_text = " ".join(
                b.get("text", "") for b in err_content
                if isinstance(b, dict) and b.get("type") == "text"
            )
        else:
            error_text = str(err_content) if err_content else ""
        error_text = (redact_secrets(error_text) or "")[:2000]
        errors.append({
            "tool_use_id": tool_use_id,
            "error_text": error_text,
            "error_sig": _normalize_error_sig(error_text),
        })

    return errors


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
    ts = _normalize_timestamp(obj.get("timestamp", ""))

    user_text = None
    if event_type == "user":
        content = message.get("content")
        if content:
            user_text = redact_secrets(_extract_user_text(content))

    # PR16: extract tool_use / tool_result data from message content
    cmd_events: list = []
    artifacts_: list = []
    tool_errors: list = []
    if event_type == "assistant":
        cmd_events, artifacts_ = _extract_tool_uses(obj, uuid_, ts)
    elif event_type == "user":
        tool_errors = _extract_tool_errors(obj)

    return {
        "uuid": uuid_,
        "request_id": obj.get("requestId"),
        "session_id": obj.get("sessionId", ""),
        "file_path": file_path,
        "event_type": event_type,
        "model": model,
        "timestamp": ts,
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
        # PR16 side-channel data (not stored in events; consumed by parse_file)
        "_cmd_events": cmd_events,
        "_artifacts": artifacts_,
        "_tool_errors": tool_errors,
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
            for ce in ev.get("_cmd_events", []):
                try:
                    upsert_command_event(conn, ce)
                except Exception as e:
                    logger.warning("Failed to upsert command_event %s: %s", ce.get("tool_use_id"), e)
            for art in ev.get("_artifacts", []):
                try:
                    upsert_artifact(conn, art)
                except Exception as e:
                    logger.warning("Failed to upsert artifact %s: %s", art.get("tool_use_id"), e)
            for te in ev.get("_tool_errors", []):
                try:
                    update_command_event_error(conn, te["tool_use_id"], te["error_text"], te["error_sig"])
                except Exception as e:
                    logger.warning("Failed to update command_event error %s: %s", te.get("tool_use_id"), e)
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
