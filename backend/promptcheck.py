"""
FR-004/FR-005: Deterministic encoding and truncation checks for prompt text.

scan_encoding  - detects U+FFFD replacement chars, common mojibake byte
                 sequences, and unclosed code spans.
scan_truncation - detects prompts cut mid-sentence.

Pure / deterministic (no I/O, no randomness).
All Unicode code points expressed as \\xNN escapes to avoid editor
normalization of multibyte sequences.
"""
from __future__ import annotations

import re

# ── encoding ─────────────────────────────────────────────────────────────────

# U+FFFD replacement character
_REPLACEMENT_CHAR = "�"

# Mojibake: UTF-8 text decoded as Latin-1 or CP1252.
# Using \xNN / \uNNNN escapes so the source file stays byte-stable.
#
# First byte 0xC3 appears as U+00C3 (\xc3) when Latin-1 decoded:
_C3_MOJIBAKE: list[tuple[re.Pattern, str]] = [
    (re.compile("\xc3\xa9"), "e-acute mojibake (U+00E9 as Latin-1)"),
    (re.compile("\xc3\xa8"), "e-grave mojibake (U+00E8 as Latin-1)"),
    (re.compile("\xc3\xa0"), "a-grave mojibake (U+00E0 as Latin-1)"),
    (re.compile("\xc3\xa4"), "a-umlaut mojibake (U+00E4 as Latin-1)"),
    (re.compile("\xc3\xb6"), "o-umlaut mojibake (U+00F6 as Latin-1)"),
    (re.compile("\xc3\xbc"), "u-umlaut mojibake (U+00FC as Latin-1)"),
    (re.compile("\xc3\xaa"), "e-circ mojibake (U+00EA as Latin-1)"),
]

# First byte 0xE2 appears as U+00E2 (\xe2) when Latin-1 decoded:
# These cover smart quotes and dashes that went through CP1252.
_E2_MOJIBAKE: list[tuple[re.Pattern, str]] = [
    # right single quote U+2019 -> UTF-8 E2 80 99 -> CP1252: \xe2€™
    (re.compile("\xe2€™"), "right-single-quote mojibake"),
    # left double quote U+201C -> UTF-8 E2 80 9C -> CP1252: \xe2€œ
    (re.compile("\xe2€œ"), "left-double-quote mojibake"),
    # bullet U+2022 -> UTF-8 E2 80 A2 -> CP1252: \xe2€\xa2
    (re.compile("\xe2€\xa2"), "bullet mojibake"),
]

_ALL_MOJIBAKE = _C3_MOJIBAKE + _E2_MOJIBAKE

_ENCODING_BLOCK_THRESHOLD = 3


def _ascii_safe_preview(text: str, start: int, length: int = 60) -> str:
    snippet = text[max(0, start - 10) : start + length]
    return snippet.encode("ascii", errors="replace").decode("ascii")


def scan_encoding(text: str) -> dict:
    """
    Scan text for encoding corruption.

    Returns:
        encoding_warning_count  int
        locations               list[{pos, kind, preview}]
        ascii_safe_preview      str  (first hit or empty)
        would_block             bool  (count >= threshold)
    """
    locations: list[dict] = []

    for m in re.finditer(re.escape(_REPLACEMENT_CHAR), text):
        locations.append({
            "pos": m.start(),
            "kind": "replacement_char (U+FFFD)",
            "preview": _ascii_safe_preview(text, m.start()),
        })

    for pattern, kind in _ALL_MOJIBAKE:
        for m in pattern.finditer(text):
            locations.append({
                "pos": m.start(),
                "kind": kind,
                "preview": _ascii_safe_preview(text, m.start()),
            })

    locations.sort(key=lambda x: x["pos"])
    count = len(locations)
    return {
        "encoding_warning_count": count,
        "locations": locations,
        "ascii_safe_preview": locations[0]["preview"] if locations else "",
        "would_block": count >= _ENCODING_BLOCK_THRESHOLD,
    }


# ── truncation ────────────────────────────────────────────────────────────────

_DANGLING_WORDS = re.compile(
    r"\b(and|or|but|so|if|the|a|an|to|with|for|by|of|in|on|at|that|which|who"
    r"|when|where|because|although|unless|since|while|after|before|until)\s*$",
    re.IGNORECASE,
)

_DANGLING_PUNCT = re.compile(r"[,(\[:]\s*$")

_OPEN_FENCE = re.compile(r"^```", re.MULTILINE)

_TRUNCATION_SCORE_THRESHOLD = 0.5


def scan_truncation(text: str) -> dict:
    """
    Scan text for mid-sentence truncation signals.

    Returns:
        truncation_score    float 0-1
        suspicious_line     str | None
        blocking_reason     str | None
        would_block         bool  (score >= threshold)
    """
    if not text or not text.strip():
        return {
            "truncation_score": 0.0,
            "suspicious_line": None,
            "blocking_reason": None,
            "would_block": False,
        }

    lines = text.splitlines()
    last_nonempty = next((ln for ln in reversed(lines) if ln.strip()), None)

    score = 0.0
    suspicious_line: str | None = None
    blocking_reason: str | None = None

    if last_nonempty:
        stripped = last_nonempty.rstrip()

        if _DANGLING_WORDS.search(stripped):
            score += 0.6
            suspicious_line = stripped
            blocking_reason = "Last line ends with a dangling conjunction/preposition"
        elif _DANGLING_PUNCT.search(stripped):
            score += 0.5
            suspicious_line = stripped
            blocking_reason = "Last line ends with dangling punctuation (comma/open-paren/colon)"
        elif len(stripped) < 15 and not re.match(r"^[-*#>]", stripped):
            score += 0.2
            suspicious_line = stripped

    fences = len(_OPEN_FENCE.findall(text))
    if fences % 2 != 0:
        score = min(score + 0.4, 1.0)
        if not blocking_reason:
            blocking_reason = (
                f"Odd number of code fences ({fences})"
                " -- likely truncated inside a code block"
            )
            suspicious_line = suspicious_line or last_nonempty

    score = min(score, 1.0)
    return {
        "truncation_score": round(score, 3),
        "suspicious_line": suspicious_line,
        "blocking_reason": blocking_reason,
        "would_block": score >= _TRUNCATION_SCORE_THRESHOLD,
    }


def run_safety_checks(text: str | None) -> dict:
    """Run both checks and return a combined dict."""
    t = text or ""
    enc = scan_encoding(t)
    trunc = scan_truncation(t)
    return {
        "encoding": enc,
        "truncation": trunc,
        "would_block": enc["would_block"] or trunc["would_block"],
    }


# ── deterministic quality scoring (FR-010) ────────────────────────────────────

# Checks where True = the good feature IS present (contributes +1 to score)
_POSITIVE_CHECKS = frozenset({
    "has_single_pr_scope",
    "has_acceptance_criteria",
    "has_gate_or_precondition",
    "has_stop_condition",
    "has_loop_budget",
})
# Checks where True = a problem IS present (False contributes +1 to score)
_NEGATIVE_CHECKS = frozenset({
    "has_encoding_artifacts",
    "has_truncation_risk",
    "has_repeated_boilerplate",
})

_SCOPE_HINTS = [
    "your scope", "only this", "do only this", "scope (do only",
    "this scope", "pr scope", "single pr", "do only", "this task",
    "your scope (do",
]
_AC_HINTS = [
    "acceptance", "you must be able to demonstrate",
    "ac:", "criteria", "must pass", "must demonstrate", "must show",
    "acceptance items",
]
_GATE_HINTS = [
    "gate", "precondition", "prerequisite", "depends on",
    "gate / precondition", "gate/precondition", "pytest green",
]
_STOP_HINTS = [
    "stop condition", "do not start", "do not proceed", "stay strictly",
    "handoff", "stay inside", "must stop", "strictly inside",
    "required outputs", "halt the chain",
]
_LOOP_HINTS = [
    "loop budget", "bounded loop", "one bounded", "loop limit",
    "→review", "->review", "implement→", "loop, then stop",
]


def score_quality(text: str) -> dict:
    """
    FR-010: Deterministic prompt quality checks — no LLM call.

    Returns:
        checks:      dict[str, bool]  — per-check result (True = present)
        score:       int  0-10        — deterministic quality score
        suggestions: list[str]        — rewrite hints for failing checks
    """
    from collections import Counter  # noqa: PLC0415

    t = text or ""
    tl = t.lower()

    # ── positive checks (True = good feature present) ─────────────────────────

    has_single_pr_scope = (
        any(p in tl for p in _SCOPE_HINTS)
        or bool(re.search(r'\bthis\s+pr\b', tl))
    )

    has_acceptance_criteria = any(p in tl for p in _AC_HINTS)

    has_gate_or_precondition = (
        any(p in tl for p in _GATE_HINTS)
        or bool(re.search(r"pr\d+\s+green", tl))
    )

    has_stop_condition = (
        any(p in tl for p in _STOP_HINTS)
        or bool(re.search(r"do not start the next", tl))
    )

    has_loop_budget = (
        any(p in tl for p in _LOOP_HINTS)
        or bool(re.search(r"implement.*review.*loop", tl))
        or bool(re.search(r"loop.*then\s+stop", tl))
    )

    # ── negative checks (True = problem present; False = clean) ───────────────

    enc = scan_encoding(t)
    # Any encoding artifact (even one) is a quality signal
    has_encoding_artifacts = enc["encoding_warning_count"] > 0

    trunc = scan_truncation(t)
    has_truncation_risk = trunc["would_block"]

    # Repeated boilerplate: any non-trivial line (>= 50 chars) appearing 2+ times
    non_trivial = [ln.strip() for ln in t.splitlines() if len(ln.strip()) >= 50]
    counts = Counter(non_trivial)
    has_repeated_boilerplate = any(c >= 2 for c in counts.values())

    checks: dict[str, bool] = {
        "has_single_pr_scope":      has_single_pr_scope,
        "has_acceptance_criteria":  has_acceptance_criteria,
        "has_gate_or_precondition": has_gate_or_precondition,
        "has_stop_condition":       has_stop_condition,
        "has_loop_budget":          has_loop_budget,
        "has_encoding_artifacts":   has_encoding_artifacts,
        "has_truncation_risk":      has_truncation_risk,
        "has_repeated_boilerplate": has_repeated_boilerplate,
    }

    # Score: one point per passing condition (positive=True, negative=False)
    passing = sum(
        1 for k, v in checks.items()
        if (k in _POSITIVE_CHECKS and v) or (k in _NEGATIVE_CHECKS and not v)
    )
    score = round(passing / len(checks) * 10)

    # Rewrite suggestions for each failing condition
    suggestions: list[str] = []
    if not has_single_pr_scope:
        suggestions.append(
            "Add a clear scope statement, e.g. 'Your scope (do ONLY this): ...'"
        )
    if not has_acceptance_criteria:
        suggestions.append(
            "Add an 'Acceptance' section with testable criteria: "
            "'you must be able to demonstrate X passes'"
        )
    if not has_gate_or_precondition:
        suggestions.append(
            "Add a 'Gate / precondition' section: e.g. 'PR5 green; pytest green'"
        )
    if not has_stop_condition:
        suggestions.append(
            "Add a stop condition: 'Stay strictly inside this PR's scope. "
            "Do not start the next milestone.'"
        )
    if not has_loop_budget:
        suggestions.append(
            "Specify a loop budget: 'one bounded implement→review loop, then stop'"
        )
    if has_encoding_artifacts:
        suggestions.append(
            f"Fix {enc['encoding_warning_count']} encoding artifact(s) "
            "(replacement chars or mojibake sequences detected)"
        )
    if has_truncation_risk:
        suggestions.append(
            "Text may be truncated: "
            + (trunc.get("blocking_reason") or "truncation signal detected")
        )
    if has_repeated_boilerplate:
        top = max(counts, key=lambda k: counts[k])
        suggestions.append(
            f"Remove repeated boilerplate (e.g. line '{top[:60]}…' appears "
            f"{counts[top]}× — reduces clarity and wastes tokens)"
        )

    return {
        "checks":      checks,
        "score":       score,
        "suggestions": suggestions,
    }
