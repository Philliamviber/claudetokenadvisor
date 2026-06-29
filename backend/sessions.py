"""
Group parsed events into:
  - Prompts (1 user msg + all assistant turns until next user msg)
  - CC sessions (per JSONL file / sessionId)
  - 5-hour rolling usage windows (gap-based)
  - Weekly per-model buckets
Subagent tokens roll up into parent prompt AND tracked separately.
"""
import logging
import re
from datetime import datetime, timezone, timedelta
from typing import Optional
from .db import get_conn, upsert_prompt, upsert_session, upsert_window
from .pricing import compute_turn_cost

logger = logging.getLogger(__name__)

# Matches <uuid>/subagents/agent-N pattern in file paths (forward or backslash)
_SUBAGENT_PATH_RE = re.compile(
    r'[/\\]([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})[/\\]subagents[/\\]agent-',
    re.IGNORECASE,
)

WINDOW_DURATION = timedelta(hours=5)
WINDOW_GAP_THRESHOLD = timedelta(hours=5)  # no activity for 5h → new window

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _parse_ts(ts: str) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _ts_key(ts_str: str) -> datetime:
    """Sort key: parsed UTC datetime, falling back to epoch for unparseable strings."""
    return _parse_ts(ts_str) or _EPOCH


def extract_parent_session_id(file_path: str) -> Optional[str]:
    """Extract parent session UUID from a subagent file path.

    Subagent paths follow: .../<parent-uuid>/subagents/agent-N.jsonl
    Returns None if the path does not match the subagent layout.
    """
    if not file_path:
        return None
    m = _SUBAGENT_PATH_RE.search(file_path)
    return m.group(1).lower() if m else None


def _build_subagent_map(events: list[dict]) -> dict[str, str]:
    """Return {subagent_session_id: parent_session_id} derived from file-path linkage."""
    sub_map: dict[str, str] = {}
    for ev in events:
        if ev.get("is_sidechain") and ev.get("session_id"):
            parent_sid = extract_parent_session_id(ev.get("file_path", ""))
            if parent_sid:
                sub_map[ev["session_id"]] = parent_sid
    return sub_map


def _build_subagent_map_from_db(conn) -> dict[str, str]:
    """Query the DB for all sidechain events and build the subagent → parent map."""
    rows = conn.execute(
        "SELECT DISTINCT session_id, file_path FROM events WHERE is_sidechain = 1"
    ).fetchall()
    sub_map: dict[str, str] = {}
    for row in rows:
        sid = row["session_id"]
        parent_sid = extract_parent_session_id(row["file_path"])
        if sid and parent_sid:
            sub_map[sid] = parent_sid
    return sub_map


def _invert_map(sub_map: dict[str, str]) -> dict[str, set]:
    """Invert {sub_sid: parent_sid} → {parent_sid: {sub_sid, ...}}."""
    inv: dict[str, set] = {}
    for sub_sid, parent_sid in sub_map.items():
        inv.setdefault(parent_sid, set()).add(sub_sid)
    return inv


def _sum_tokens(events: list[dict]) -> dict:
    totals = {
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "total_cache_read_tokens": 0,
        "total_cache_write_5m_tokens": 0,
        "total_cache_write_1h_tokens": 0,
    }
    cost = 0.0
    model = None
    for e in events:
        totals["total_input_tokens"] += e.get("input_tokens", 0) or 0
        totals["total_output_tokens"] += e.get("output_tokens", 0) or 0
        totals["total_cache_read_tokens"] += e.get("cache_read_input_tokens", 0) or 0
        totals["total_cache_write_5m_tokens"] += e.get("cache_write_5m_tokens", 0) or 0
        totals["total_cache_write_1h_tokens"] += e.get("cache_write_1h_tokens", 0) or 0
        nc = e.get("notional_cost")
        if nc is not None:
            cost += nc
        if e.get("model"):
            model = e["model"]
    return totals, cost, model


def build_prompts(events: list[dict]) -> list[dict]:
    """
    Group events into prompts.
    A prompt = one non-sidechain user event + all subsequent assistant events until the
    next non-sidechain user event.  Sidechain assistant events (subagent turns) are rolled
    up into the enclosing prompt's subagent subtotals.
    """
    sorted_events = sorted(events, key=lambda e: _ts_key(e.get("timestamp", "")))

    prompts = []
    i = 0
    while i < len(sorted_events):
        ev = sorted_events[i]
        # Skip non-user events AND sidechain user events — they are not prompt starters
        if ev["event_type"] != "user" or ev.get("is_sidechain"):
            i += 1
            continue

        user_ev = ev
        # Collect following assistant events until next non-sidechain user event
        j = i + 1
        turn_events = []
        subagent_events = []
        while j < len(sorted_events):
            nev = sorted_events[j]
            if nev["event_type"] == "user" and not nev.get("is_sidechain"):
                break
            if nev["event_type"] == "assistant":
                if nev.get("is_sidechain"):
                    subagent_events.append(nev)
                else:
                    turn_events.append(nev)
            j += 1

        all_assistant = turn_events + subagent_events
        totals, cost, model = _sum_tokens(all_assistant)
        sub_totals, _, _ = _sum_tokens(subagent_events)

        subagent_fanout = len({e["session_id"] for e in subagent_events if e.get("session_id")})

        # Determine dominant model (most expensive / most output)
        if not model and turn_events:
            model = turn_events[-1].get("model")

        prompt = {
            "prompt_uuid": user_ev["uuid"],
            "session_id": user_ev["session_id"],
            "window_id": None,  # filled in by assign_windows
            "timestamp": user_ev["timestamp"],
            "model": model,
            "total_input_tokens": totals["total_input_tokens"],
            "total_output_tokens": totals["total_output_tokens"],
            "total_cache_read_tokens": totals["total_cache_read_tokens"],
            "total_cache_write_5m_tokens": totals["total_cache_write_5m_tokens"],
            "total_cache_write_1h_tokens": totals["total_cache_write_1h_tokens"],
            "subagent_input_tokens": sub_totals["total_input_tokens"],
            "subagent_output_tokens": sub_totals["total_output_tokens"],
            "has_subagents": 1 if subagent_events else 0,
            "subagent_fanout": subagent_fanout,
            "notional_cost": cost if cost > 0 else None,
            "user_text": user_ev.get("user_text"),
        }
        prompts.append(prompt)
        i = j if j > i else i + 1

    return prompts


def assign_windows(prompts: list[dict]) -> list[dict]:
    """
    Assign each prompt to a 5-hour rolling usage window.
    A new window starts when there's a gap > 5h since the last event,
    OR when the current window has exceeded 5h duration.
    Returns list of window dicts.
    """
    if not prompts:
        return []

    sorted_prompts = sorted(prompts, key=lambda p: _ts_key(p.get("timestamp", "")))

    windows: list[dict] = []
    current_window_start: Optional[datetime] = None
    current_window_id: Optional[str] = None
    last_ts: Optional[datetime] = None

    for prompt in sorted_prompts:
        ts = _parse_ts(prompt["timestamp"])
        if ts is None:
            continue

        # Start a new window if no current window, or gap > threshold, or duration exceeded
        need_new = (
            current_window_start is None
            or (last_ts and (ts - last_ts) > WINDOW_GAP_THRESHOLD)
            or (ts - current_window_start) > WINDOW_DURATION
        )

        if need_new:
            current_window_start = ts
            current_window_id = ts.isoformat()
            windows.append({
                "window_id": current_window_id,
                "start_time": ts.isoformat(),
                "end_time": ts.isoformat(),
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "total_cache_read_tokens": 0,
                "total_cache_write_5m_tokens": 0,
                "total_cache_write_1h_tokens": 0,
                "notional_cost": 0.0,
                "prompt_count": 0,
            })

        # Assign window to prompt
        prompt["window_id"] = current_window_id

        # Update window totals
        w = windows[-1]
        w["end_time"] = ts.isoformat()
        w["total_input_tokens"] += prompt.get("total_input_tokens", 0) or 0
        w["total_output_tokens"] += prompt.get("total_output_tokens", 0) or 0
        w["total_cache_read_tokens"] += prompt.get("total_cache_read_tokens", 0) or 0
        w["total_cache_write_5m_tokens"] += prompt.get("total_cache_write_5m_tokens", 0) or 0
        w["total_cache_write_1h_tokens"] += prompt.get("total_cache_write_1h_tokens", 0) or 0
        nc = prompt.get("notional_cost") or 0
        w["notional_cost"] = (w.get("notional_cost") or 0) + nc
        w["prompt_count"] += 1

        last_ts = ts

    return windows


def build_cc_sessions(events: list[dict]) -> list[dict]:
    """Group events into CC sessions (one per unique session_id)."""
    by_session: dict[str, list[dict]] = {}
    file_by_session: dict[str, str] = {}
    for ev in events:
        sid = ev.get("session_id", "")
        by_session.setdefault(sid, []).append(ev)
        file_by_session[sid] = ev.get("file_path", "")

    sessions = []
    for sid, evs in by_session.items():
        sorted_evs = sorted(evs, key=lambda e: _ts_key(e.get("timestamp", "")))
        totals, cost, _ = _sum_tokens(
            [e for e in sorted_evs if e["event_type"] == "assistant"]
        )
        cwd = next((e.get("cwd") for e in sorted_evs if e.get("cwd")), None)
        branch = next((e.get("git_branch") for e in sorted_evs if e.get("git_branch")), None)
        notional_cost = cost if cost > 0 else None
        is_lifecycle = 1 if (totals["total_output_tokens"] == 0 and not notional_cost) else 0
        sessions.append({
            "session_id": sid,
            "file_path": file_by_session[sid],
            "cwd": cwd,
            "git_branch": branch,
            "start_time": sorted_evs[0]["timestamp"] if sorted_evs else None,
            "end_time": sorted_evs[-1]["timestamp"] if sorted_evs else None,
            "event_count": len(sorted_evs),
            **totals,
            "notional_cost": notional_cost,
            "is_lifecycle": is_lifecycle,
        })
    return sessions


def incremental_rebuild(new_events: list[dict]) -> dict:
    """
    Incremental rebuild: re-processes only sessions/prompts for session_ids
    touched by new_events.  Windows are re-assigned globally from the prompts
    table (lightweight — no raw_json blobs).

    Falls back to a no-op when new_events is empty.

    Subagent awareness (PR4): if a touched session is a subagent session, its
    parent session is also added to the rebuild set so parent prompt totals stay
    accurate.  Subagent events are then merged into the parent's build_prompts
    call rather than building standalone prompts.
    """
    if not new_events:
        return {"sessions": 0, "prompts": 0, "windows": 0}

    touched = {ev["session_id"] for ev in new_events if ev.get("session_id")}
    if not touched:
        return {"sessions": 0, "prompts": 0, "windows": 0}

    conn = get_conn()
    try:
        # Build full subagent map from DB (new events are already committed)
        sub_map = _build_subagent_map_from_db(conn)
        parent_to_subs = _invert_map(sub_map)

        # Expand touched set: if a subagent session was touched, also touch its parent
        for sid in list(touched):
            parent = sub_map.get(sid)
            if parent:
                touched.add(parent)

        # Only rebuild non-subagent sessions; subagent events come in via parent
        parent_sids = {sid for sid in touched if sid not in sub_map}

        total_prompts = 0
        for sid in parent_sids:
            # Fetch parent-session events
            parent_rows = conn.execute(
                "SELECT * FROM events WHERE session_id = ?", (sid,)
            ).fetchall()
            session_events = [dict(r) for r in parent_rows]

            # Merge in linked subagent events
            for sub_sid in parent_to_subs.get(sid, set()):
                sub_rows = conn.execute(
                    "SELECT * FROM events WHERE session_id = ?", (sub_sid,)
                ).fetchall()
                session_events.extend(dict(r) for r in sub_rows)

            if not session_events:
                continue

            for s in build_cc_sessions(session_events):
                upsert_session(conn, s)

            prompts = build_prompts(session_events)
            total_prompts += len(prompts)
            for p in prompts:
                upsert_prompt(conn, p)

        # Re-assign windows globally from all prompts (no raw_json — lightweight)
        all_prompt_rows = conn.execute("SELECT * FROM prompts").fetchall()
        all_prompts = [dict(r) for r in all_prompt_rows]
        windows = assign_windows(all_prompts)
        for w in windows:
            upsert_window(conn, w)
        for p in all_prompts:
            conn.execute(
                "UPDATE prompts SET window_id = ? WHERE prompt_uuid = ?",
                (p["window_id"], p["prompt_uuid"]),
            )

        conn.commit()
        logger.info(
            "Incremental rebuild complete: %d sessions, %d prompts, %d windows",
            len(parent_sids), total_prompts, len(windows),
        )
        return {
            "sessions": len(parent_sids),
            "prompts": total_prompts,
            "windows": len(windows),
        }
    finally:
        conn.close()


def rebuild_all():
    """
    Full rebuild of prompts, sessions, windows from events already in DB.
    Called after parse_all().
    """
    conn = get_conn()
    try:
        # Fetch all events
        rows = conn.execute(
            "SELECT * FROM events ORDER BY timestamp"
        ).fetchall()
        events = [dict(r) for r in rows]
        logger.info("Rebuilding sessions/prompts/windows from %d events", len(events))

        # Build subagent linkage: subagent_session_id → parent_session_id
        sub_map = _build_subagent_map(events)
        parent_to_subs = _invert_map(sub_map)

        # Build CC sessions (one row per session_id, including subagent sessions)
        cc_sessions = build_cc_sessions(events)
        for s in cc_sessions:
            upsert_session(conn, s)

        # Build prompts: parent sessions get subagent events merged in
        all_prompts = []
        by_session: dict[str, list[dict]] = {}
        for ev in events:
            by_session.setdefault(ev["session_id"], []).append(ev)

        for sid, evs in by_session.items():
            if sid in sub_map:
                # Subagent session — events handled via parent; skip standalone prompt build
                continue
            # Merge in events from all linked subagent sessions
            combined = list(evs)
            for sub_sid in parent_to_subs.get(sid, set()):
                combined.extend(by_session.get(sub_sid, []))
            prompts = build_prompts(combined)
            all_prompts.extend(prompts)

        # Assign windows globally (across all sessions)
        windows = assign_windows(all_prompts)
        for w in windows:
            upsert_window(conn, w)

        # Persist prompts (now with window_id)
        for p in all_prompts:
            upsert_prompt(conn, p)

        conn.commit()
        logger.info(
            "Rebuild complete: %d sessions, %d prompts, %d windows",
            len(cc_sessions), len(all_prompts), len(windows),
        )
        return {
            "sessions": len(cc_sessions),
            "prompts": len(all_prompts),
            "windows": len(windows),
        }
    finally:
        conn.close()
