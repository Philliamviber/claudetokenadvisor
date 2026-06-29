"""
FR-014 — Prompt boilerplate deduplication advisor.

Splits prompt user_text into sections (on blank lines / markdown headers),
hashes normalized content, identifies sections repeated across many prompts,
and estimates the token + notional-cost saving from moving them into shared
context (CLAUDE.md / plan.md / shared prompt prefix).

All cost figures are notional estimates using pricing.json input rates.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3

from .config import load_pricing

_REPRESENTATIVE_MODEL = "claude-sonnet-4-6"
_MIN_SECTION_CHARS = 60
_MIN_OCCURRENCES = 2
_CHARS_PER_TOKEN = 4.0

_HEADER_RE = re.compile(r"^#{1,6}\s", re.MULTILINE)


def _representative_rate() -> float:
    rates = load_pricing()
    return float(rates.get(_REPRESENTATIVE_MODEL, {}).get("input", 3.0))


def _split_sections(text: str) -> list[str]:
    """Split text into sections on blank lines or markdown headers."""
    marked = _HEADER_RE.sub("\x00\\g<0>", text)
    raw = re.split(r"\x00|\n\n+", marked)
    return [s.strip() for s in raw if len(s.strip()) >= _MIN_SECTION_CHARS]


def _normalize(section: str) -> str:
    return re.sub(r"\s+", " ", section).strip().lower()


def _hash_section(normalized: str) -> str:
    return hashlib.sha256(normalized.encode()).hexdigest()[:16]


def _estimate_tokens(text: str) -> int:
    return max(1, round(len(text) / _CHARS_PER_TOKEN))


def _move_to_suggestion(section: str) -> str:
    lower = section.lower()
    if any(kw in lower for kw in (
        "claude.md", "convention", "instruction", "always ", "never ", "must ",
        "shared context", "rule ", "adhere", "important:",
    )):
        return "CLAUDE.md"
    if any(kw in lower for kw in (
        "plan", "milestone", "phase", "scope", "objective", "acceptance",
        "precondition", "gate", "handoff",
    )):
        return "plan.md"
    return "shared prompt prefix"


def find_repeated_sections(
    conn: sqlite3.Connection,
    min_occurrences: int = _MIN_OCCURRENCES,
) -> list[dict]:
    """
    Scan all prompts and return sections repeated across ≥ min_occurrences prompts.

    Returns list sorted by estimated_saving_tokens DESC; each entry has:
      hash, occurrences, repeated_token_count, sample_text,
      move_to, estimated_saving_tokens, estimated_saving_usd.
    """
    rows = conn.execute(
        "SELECT user_text FROM prompts WHERE user_text IS NOT NULL AND user_text != ''"
    ).fetchall()

    hash_map: dict[str, dict] = {}

    for row in rows:
        text = row["user_text"] or ""
        seen: set[str] = set()
        for section in _split_sections(text):
            normalized = _normalize(section)
            h = _hash_section(normalized)
            if h in seen:
                continue
            seen.add(h)
            if h not in hash_map:
                hash_map[h] = {
                    "occurrences": 0,
                    "sample_text": section[:500],
                    "token_count": _estimate_tokens(section),
                    "move_to": _move_to_suggestion(section),
                }
            hash_map[h]["occurrences"] += 1

    rate = _representative_rate()
    results: list[dict] = []

    for h, data in hash_map.items():
        if data["occurrences"] < min_occurrences:
            continue
        occ = data["occurrences"]
        tok = data["token_count"]
        saving_tokens = tok * (occ - 1)
        results.append({
            "hash": h,
            "occurrences": occ,
            "repeated_token_count": tok * occ,
            "sample_text": data["sample_text"],
            "move_to": data["move_to"],
            "estimated_saving_tokens": saving_tokens,
            "estimated_saving_usd": round(saving_tokens * rate / 1_000_000, 6),
        })

    results.sort(key=lambda r: r["estimated_saving_tokens"], reverse=True)
    return results
