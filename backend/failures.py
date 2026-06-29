"""
FR-015: Redflag-first failure reporting.

For each red/blocked pr_run in a run, read the redflag file body to produce:
  - one_line_reason: first substantive line from the body
  - recommended_action: explicit action line or last substantive line

orchestrator_dir defaults to REPO_ROOT / ".orchestrator"; pass explicitly in tests.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

_FLAG_FILE_RE = re.compile(r"(red|green|yellow)flagpr(\d+)\.md", re.IGNORECASE)
_STATUS_RE = re.compile(r"^STATUS:\s*\S+", re.IGNORECASE)
_ACTION_PREFIXES = (
    "human decision:",
    "recommended action:",
    "next action:",
    "action needed:",
    "action:",
    "decision:",
    "resolve by:",
    "fix:",
)


def _read_flag_body(flags_dir: Path, pr_number: int) -> str:
    """Return the body (lines after STATUS:) of any flag file for prN."""
    if not flags_dir.exists():
        return ""
    for candidate in flags_dir.glob(f"*flagpr{pr_number}.md"):
        if not _FLAG_FILE_RE.search(candidate.name):
            continue
        try:
            text = candidate.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        lines = text.splitlines()
        body_lines = lines[1:] if lines else []
        return "\n".join(body_lines).strip()
    return ""


def _extract_one_line_reason(body: str) -> str:
    """First non-empty, non-STATUS line; truncated to 200 chars."""
    if not body:
        return "No reason provided in flag file."
    for line in body.splitlines():
        line = line.strip()
        if line and not _STATUS_RE.match(line):
            return line[:200]
    return "No reason provided in flag file."


def _extract_recommended_action(body: str) -> str:
    """
    Look for a line starting with a known action prefix; otherwise return
    the last substantive line (often the human-decision sentence).
    """
    if not body:
        return "Review flag file and resolve manually."

    lines = body.splitlines()

    for line in lines:
        stripped = line.strip()
        lower = stripped.lower()
        for prefix in _ACTION_PREFIXES:
            if lower.startswith(prefix):
                after = stripped[len(prefix):].strip()
                return after if after else stripped

    for line in reversed(lines):
        stripped = line.strip()
        if stripped:
            return stripped[:200]

    return "Review flag file and resolve manually."


def get_run_failures(
    conn,
    run_id: str,
    orchestrator_dir: Optional[Path] = None,
) -> dict:
    """
    Return all failed (redflag/blocked) pr_runs for run_id, redflag-first.

    Response shape:
      {
        run_id, failures: [{pr_number, flag_status, status, one_line_reason,
          recommended_action, session_id, pr_run_id}],
        run_summary: {redflag_count, redflags, blocked_count}
      }
    """
    if orchestrator_dir is None:
        from .config import REPO_ROOT  # noqa: PLC0415
        orchestrator_dir = REPO_ROOT / ".orchestrator"
    flags_dir = orchestrator_dir / "flags"

    rows = conn.execute(
        """
        SELECT id, pr_number, session_id, flag_status, status
        FROM pr_runs
        WHERE run_id = ?
          AND status IN ('redflag', 'blocked', 'failed')
        ORDER BY
          CASE status WHEN 'redflag' THEN 0 WHEN 'blocked' THEN 1 ELSE 2 END,
          pr_number ASC
        """,
        (run_id,),
    ).fetchall()

    failures = []
    redflag_prs: list[int] = []
    blocked_count = 0

    for row in rows:
        pr_number = row["pr_number"]
        status = row["status"]
        flag_status = row["flag_status"] or "unknown"

        body = _read_flag_body(flags_dir, pr_number)
        failures.append({
            "pr_number": pr_number,
            "flag_status": flag_status,
            "status": status,
            "one_line_reason": _extract_one_line_reason(body),
            "recommended_action": _extract_recommended_action(body),
            "session_id": row["session_id"],
            "pr_run_id": row["id"],
        })
        if status == "redflag":
            redflag_prs.append(pr_number)
        elif status == "blocked":
            blocked_count += 1

    return {
        "run_id": run_id,
        "failures": failures,
        "run_summary": {
            "redflag_count": len(redflag_prs),
            "redflags": redflag_prs,
            "blocked_count": blocked_count,
        },
    }
