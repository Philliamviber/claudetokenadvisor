"""
FR-002: Run grouping — reconstruct orchestration runs from DB sessions + .orchestrator/ artifacts.

Two paths:
  orchestrator  — .orchestrator/prompts/prN.md + flags/*flagprN.md exist; links sessions by cwd+timestamp.
  inferred      — no .orchestrator/; cluster non-lifecycle sessions sharing repo+branch with <30m gap.
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

from .db import get_conn, upsert_run, upsert_pr_run

logger = logging.getLogger(__name__)

_GAP_MINUTES = 30
_FLAG_RE = re.compile(r"(green|red|yellow)flagpr(\d+)\.md", re.IGNORECASE)
_PROMPT_RE = re.compile(r"pr(\d+)\.md", re.IGNORECASE)
_STATUS_LINE_RE = re.compile(r"^STATUS:\s*(\w+)", re.IGNORECASE)
_BLOCKING_MARKERS = frozenset({"BLOCKED", "HALT", "STOP"})


# ---------------------------------------------------------------------------
# Timestamp helpers
# ---------------------------------------------------------------------------

def _parse_ts(ts: str | None) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _iso(dt: datetime) -> str:
    return dt.isoformat()


# ---------------------------------------------------------------------------
# Stable run_id derivation (deterministic, not random)
# ---------------------------------------------------------------------------

def _stable_run_id(seed: str) -> str:
    return hashlib.sha1(seed.encode()).hexdigest()[:32]  # noqa: S324


# ---------------------------------------------------------------------------
# Internal: query non-lifecycle sessions
# ---------------------------------------------------------------------------

def _fetch_non_lc_sessions(conn) -> list[dict]:
    rows = conn.execute(
        """
        SELECT session_id, cwd, git_branch, start_time, end_time,
               notional_cost, total_input_tokens, total_output_tokens,
               total_cache_read_tokens, total_cache_write_5m_tokens,
               total_cache_write_1h_tokens
        FROM sessions
        WHERE is_lifecycle = 0
          AND start_time IS NOT NULL
        ORDER BY start_time ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def _repo_from_cwd(cwd: str | None) -> str | None:
    if not cwd:
        return None
    return Path(cwd.replace("\\", "/")).name or None


# ---------------------------------------------------------------------------
# Orchestrator path
# ---------------------------------------------------------------------------

def _parse_flag_file(flags_dir: Path, pr_num: int) -> tuple[str, str]:
    """
    Read flag file for prN; treat first line of file content as authoritative.
    Returns (flag_status, pr_status).
    Tolerates missing or malformed files — returns ('unknown', 'unknown').
    """
    for candidate in flags_dir.glob(f"*flagpr{pr_num}.md"):
        if not _FLAG_RE.search(candidate.name):
            continue
        try:
            lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return "unknown", "unknown"
        if not lines:
            return "unknown", "unknown"
        m = _STATUS_LINE_RE.match(lines[0].strip())
        if not m:
            return "unknown", "unknown"
        word = m.group(1).upper()
        if word == "GREEN":
            return "GREEN", "success"
        if word == "RED":
            return "RED", "redflag"
        if word in _BLOCKING_MARKERS:
            return "unknown", "blocked"
        return "unknown", "unknown"
    return "unknown", "unknown"


def _pr_prompt_exists(prompts_dir: Path, pr_num: int) -> bool:
    return (prompts_dir / f"pr{pr_num}.md").exists()


def _sessions_for_pr(
    sessions: list[dict],
    repo: str,
    start_dt: Optional[datetime],
    end_dt: Optional[datetime],
) -> list[dict]:
    """Return sessions whose repo matches and whose time window overlaps [start_dt, end_dt]."""
    result = []
    for s in sessions:
        if _repo_from_cwd(s.get("cwd")) != repo:
            continue
        s_start = _parse_ts(s["start_time"])
        s_end = _parse_ts(s.get("end_time")) or s_start
        if start_dt and s_end and s_end < start_dt:
            continue
        if end_dt and s_start and s_start > end_dt:
            continue
        result.append(s)
    return result


def _rollup(member_sessions: list[dict]) -> dict:
    cost = sum((s.get("notional_cost") or 0.0) for s in member_sessions)
    tokens = sum(
        (s.get("total_input_tokens") or 0)
        + (s.get("total_output_tokens") or 0)
        + (s.get("total_cache_read_tokens") or 0)
        + (s.get("total_cache_write_5m_tokens") or 0)
        + (s.get("total_cache_write_1h_tokens") or 0)
        for s in member_sessions
    )
    starts = [_parse_ts(s["start_time"]) for s in member_sessions if s.get("start_time")]
    ends   = [_parse_ts(s.get("end_time")) for s in member_sessions if s.get("end_time")]
    runtime = 0.0
    if starts and ends:
        min_s = min(dt for dt in starts if dt)
        max_e = max(dt for dt in ends if dt)
        runtime = max(0.0, (max_e - min_s).total_seconds() / 60.0)
    first_sid = member_sessions[0]["session_id"] if member_sessions else None
    return {
        "notional_cost": round(cost, 6),
        "total_tokens": tokens,
        "runtime_minutes": round(runtime, 2),
        "session_id": first_sid,
    }


def _build_orchestrator_run(
    conn,
    orchestrator_dir: Path,
    sessions: list[dict],
) -> Optional[dict]:
    """
    Read .orchestrator/ to reconstruct one run row + pr_run rows.
    Returns a dict with keys 'run' and 'pr_runs', or None if no PRs found.
    """
    prompts_dir = orchestrator_dir / "prompts"
    flags_dir   = orchestrator_dir / "flags"

    if not prompts_dir.exists():
        return None

    # Discover PR numbers from pr<N>.md files
    pr_numbers = sorted(
        int(m.group(1))
        for p in prompts_dir.glob("pr*.md")
        if (m := _PROMPT_RE.fullmatch(p.name))
    )
    if not pr_numbers:
        return None

    # Infer repo from the parent of .orchestrator/
    repo = orchestrator_dir.parent.name

    # Collect per-PR data
    pr_rows: list[dict] = []
    all_costs: list[float] = []

    # Estimate PR windows: use session groupings by order
    # For each PR, grab sessions whose cwd matches repo in order
    repo_sessions = [s for s in sessions if _repo_from_cwd(s.get("cwd")) == repo]
    repo_sessions.sort(key=lambda s: s["start_time"])

    for pr_num in pr_numbers:
        flag_status, pr_status = _parse_flag_file(flags_dir, pr_num)

        # Assign sessions to this PR by index (one session per PR ordered)
        idx = pr_numbers.index(pr_num)
        pr_sessions = repo_sessions[idx : idx + 1] if idx < len(repo_sessions) else []

        rollup = _rollup(pr_sessions)
        all_costs.append(rollup["notional_cost"])

        pr_rows.append({
            "pr_number":      pr_num,
            "session_id":     rollup["session_id"],
            "repo":           repo,
            "branch":         (pr_sessions[0].get("git_branch") if pr_sessions else None),
            "flag_status":    flag_status,
            "status":         pr_status,
            "review_score":   None,
            "notional_cost":  rollup["notional_cost"],
            "total_tokens":   rollup["total_tokens"],
            "runtime_minutes": rollup["runtime_minutes"],
            "loop_count":     None,
            "efficiency_score": None,
        })

    if not pr_rows:
        return None

    # Run-level rollup
    total_cost = round(sum(all_costs), 6)
    all_starts = [_parse_ts(s["start_time"]) for s in repo_sessions if s.get("start_time")]
    all_ends   = [_parse_ts(s.get("end_time")) for s in repo_sessions if s.get("end_time")]

    run_start = _iso(min(all_starts)) if all_starts else None
    run_end   = _iso(max(all_ends))   if all_ends   else None

    branch = repo_sessions[0].get("git_branch") if repo_sessions else None

    run_id = _stable_run_id(f"orchestrator:{repo}:{run_start or 'nostart'}")

    run = {
        "run_id":              run_id,
        "repo":                repo,
        "branch":              branch,
        "start_time":          run_start,
        "end_time":            run_end,
        "pr_count":            len(pr_rows),
        "total_notional_cost": total_cost,
        "status":              "complete",
        "source":              "orchestrator",
    }
    for pr in pr_rows:
        pr["run_id"] = run_id

    return {"run": run, "pr_runs": pr_rows}


# ---------------------------------------------------------------------------
# Inferred path
# ---------------------------------------------------------------------------

def _build_inferred_runs(sessions: list[dict]) -> list[dict]:
    """
    Cluster non-lifecycle sessions by (repo_name, git_branch) with <30-minute
    consecutive-start gaps → one run per cluster, numbered pr_number by order.
    """
    # Group by (repo, branch)
    groups: dict[tuple, list[dict]] = {}
    for s in sessions:
        repo   = _repo_from_cwd(s.get("cwd")) or "__unknown__"
        branch = s.get("git_branch") or "__unknown__"
        groups.setdefault((repo, branch), []).append(s)

    results: list[dict] = []
    for (repo, branch), group in groups.items():
        group.sort(key=lambda s: s["start_time"])

        # Split into runs by gap
        runs: list[list[dict]] = []
        current: list[dict] = [group[0]]
        for s in group[1:]:
            prev_end  = _parse_ts(current[-1].get("end_time") or current[-1]["start_time"])
            this_start = _parse_ts(s["start_time"])
            if prev_end and this_start:
                gap = (this_start - prev_end).total_seconds() / 60.0
            else:
                gap = 0.0
            if gap > _GAP_MINUTES:
                runs.append(current)
                current = [s]
            else:
                current.append(s)
        runs.append(current)

        for run_sessions in runs:
            run_seed = f"inferred:{repo}:{branch}:{run_sessions[0]['start_time']}"
            run_id   = _stable_run_id(run_seed)

            pr_rows_local: list[dict] = []
            all_costs: list[float]    = []

            for pr_num, sess in enumerate(run_sessions):
                rollup = _rollup([sess])
                all_costs.append(rollup["notional_cost"])
                pr_rows_local.append({
                    "run_id":          run_id,
                    "pr_number":       pr_num,
                    "session_id":      sess["session_id"],
                    "repo":            repo if repo != "__unknown__" else None,
                    "branch":          branch if branch != "__unknown__" else None,
                    "flag_status":     "unknown",
                    "status":          "done",
                    "review_score":    None,
                    "notional_cost":   rollup["notional_cost"],
                    "total_tokens":    rollup["total_tokens"],
                    "runtime_minutes": rollup["runtime_minutes"],
                    "loop_count":      None,
                    "efficiency_score": None,
                })

            all_starts = [_parse_ts(s["start_time"]) for s in run_sessions if s.get("start_time")]
            all_ends   = [_parse_ts(s.get("end_time")) for s in run_sessions if s.get("end_time")]

            run = {
                "run_id":              run_id,
                "repo":                repo if repo != "__unknown__" else None,
                "branch":              branch if branch != "__unknown__" else None,
                "start_time":          _iso(min(all_starts)) if all_starts else None,
                "end_time":            _iso(max(all_ends))   if all_ends   else None,
                "pr_count":            len(run_sessions),
                "total_notional_cost": round(sum(all_costs), 6),
                "status":              "complete",
                "source":              "inferred",
            }
            results.append({"run": run, "pr_runs": pr_rows_local})

    return results


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def reconstruct_runs(orchestrator_dir: Optional[Path] = None) -> int:
    """
    Scan DB sessions + optional .orchestrator/ dir and persist runs/pr_runs.
    Returns total run rows written.
    """
    conn = get_conn()
    try:
        sessions = _fetch_non_lc_sessions(conn)

        bundles: list[dict] = []

        if orchestrator_dir and orchestrator_dir.exists():
            result = _build_orchestrator_run(conn, orchestrator_dir, sessions)
            if result:
                bundles.append(result)
                # Sessions already consumed — exclude from inferred path
                orch_repo = result["run"]["repo"]
                sessions = [s for s in sessions if _repo_from_cwd(s.get("cwd")) != orch_repo]

        bundles.extend(_build_inferred_runs(sessions))

        for bundle in bundles:
            upsert_run(conn, bundle["run"])
            for pr in bundle["pr_runs"]:
                upsert_pr_run(conn, pr)

        conn.commit()
        return len(bundles)
    finally:
        conn.close()
