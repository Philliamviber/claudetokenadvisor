"""
AI advisory reviewer using the Anthropic Python SDK.
On-demand only — never called automatically.
Caches the static rubric system prompt via cache_control ephemeral.
Stores results in SQLite so re-loads don't re-run the model.
"""
import json
import logging
from datetime import datetime, timezone
from typing import Optional, Tuple
from .config import settings
from .db import get_conn
from .redact import redact_secrets

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Model constants
# ---------------------------------------------------------------------------
MODEL_SONNET = "claude-sonnet-4-6"    # default
MODEL_OPUS = "claude-opus-4-8"        # deep review
MODEL_HAIKU = "claude-haiku-4-5"      # auto/cheap mode

VALID_MODELS = {MODEL_SONNET, MODEL_OPUS, MODEL_HAIKU}

# ---------------------------------------------------------------------------
# Scoring rubric (static — gets prompt-cached)
# ---------------------------------------------------------------------------
_RUBRIC = """You are an expert Claude Code prompt advisor. Your role is to score Claude Code prompts
on a scale of 1–10 and provide actionable improvement suggestions.

SCORING RUBRIC:
Award HIGH scores (8-10) for prompts that:
- Have clear, specific scope with a single well-defined goal
- Choose the right model for the task complexity
- Use cache-friendly stable prefixes (e.g. instructions before dynamic content)
- Delegate appropriately using subagents or /clear when context gets large
- Include necessary context without bloat (no repeated large file pastes)
- Use structured output or tool definitions when appropriate
- Reference files by path rather than pasting full contents
- Have measurable success criteria

Award LOW scores (1-4) for prompts that:
- Are vague, multi-intent, or have undefined scope ("help me with X")
- Use an expensive model (Opus) for trivial formatting/lookup tasks
- Paste large amounts of code or documentation that could be referenced
- Repeat the same context that was already in the conversation
- Mix unrelated tasks in one prompt
- Have no clear deliverable or stopping criterion
- Would benefit from a /clear + fresh context instead

MEDIUM scores (5-7) for prompts with partial issues.

RESPONSE FORMAT:
You must respond with valid JSON matching this exact schema:
{
  "score": <integer 1-10>,
  "verdict": "<one sentence summary of the prompt's quality>",
  "cost_efficiency": "<explanation of why it cost what it did and whether that was avoidable>",
  "issues": ["<specific issue 1>", "<specific issue 2>"],
  "rewrite_suggestions": ["<concrete improved phrasing or approach>"],
  "claude_code_tips": ["<e.g. use /clear here, spawn subagent, use cheaper model>"],
  "syntax_hints": ["<specific Claude Code syntax or feature that would help>"]
}

Be concrete and actionable. If the prompt is excellent, say why specifically.
If it has issues, give exact rewrites. Keep arrays to 2-4 items each."""

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get_client():
    """Return an Anthropic client or raise ImportError/ValueError."""
    try:
        from anthropic import Anthropic  # noqa: PLC0415
    except ImportError as exc:
        raise ImportError("anthropic package is not installed") from exc
    api_key = settings.anthropic_api_key
    if not api_key:
        raise ValueError("ANTHROPIC_API_KEY is not configured")
    return Anthropic(api_key=api_key)


def _build_user_message(prompt_text: str, model_used: Optional[str],
                        token_summary: dict) -> str:
    """Build the user message for the review call."""
    lines = ["Please review this Claude Code prompt and score it:\n"]
    lines.append("--- PROMPT START ---")
    # Truncate very long prompts for review to keep cost bounded
    if len(prompt_text) > 8000:
        lines.append(prompt_text[:8000])
        lines.append(f"\n[... truncated, original length {len(prompt_text)} chars ...]")
    else:
        lines.append(prompt_text)
    lines.append("--- PROMPT END ---\n")

    lines.append("CONTEXT:")
    if model_used:
        lines.append(f"- Model used: {model_used}")
    if token_summary:
        inp = token_summary.get("total_input_tokens", 0)
        out = token_summary.get("total_output_tokens", 0)
        cr = token_summary.get("total_cache_read_tokens", 0)
        cw5 = token_summary.get("total_cache_write_5m_tokens", 0)
        cw1 = token_summary.get("total_cache_write_1h_tokens", 0)
        cost = token_summary.get("notional_cost")
        lines.append(f"- Input tokens: {inp:,}")
        lines.append(f"- Output tokens: {out:,}")
        lines.append(f"- Cache read tokens: {cr:,}")
        lines.append(f"- Cache write (5m) tokens: {cw5:,}")
        lines.append(f"- Cache write (1h) tokens: {cw1:,}")
        total = inp + out + cr + cw5 + cw1
        cache_ratio = (cr / total * 100) if total else 0
        lines.append(f"- Cache hit ratio: {cache_ratio:.1f}%")
        if cost is not None:
            lines.append(f"- Notional cost: ${cost:.4f}")

    lines.append("\nRespond with JSON only — no markdown fences, no commentary.")
    return "\n".join(lines)


def _parse_json_response(text: str) -> dict:
    """Extract JSON from the response text."""
    text = text.strip()
    # Strip markdown code fences if present
    if text.startswith("```"):
        lines = text.split("\n")
        # Find first { line
        start = next((i for i, l in enumerate(lines) if l.strip().startswith("{")), 1)
        end = next((i for i in range(len(lines)-1, -1, -1) if lines[i].strip() == "```"), len(lines))
        text = "\n".join(lines[start:end])
    return json.loads(text)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_cached_review(prompt_uuid: str) -> Optional[dict]:
    """Return a stored review from SQLite, or None if not reviewed yet."""
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM reviews WHERE prompt_uuid = ?", (prompt_uuid,)
        ).fetchone()
        if not row:
            return None
        r = dict(row)
        # Deserialize JSON arrays
        for field in ("issues", "rewrite_suggestions", "claude_code_tips", "syntax_hints"):
            if r.get(field):
                try:
                    r[field] = json.loads(r[field])
                except (json.JSONDecodeError, TypeError):
                    r[field] = []
        return r
    finally:
        conn.close()


def run_review(
    prompt_uuid: str,
    prompt_text: str,
    model_used: Optional[str] = None,
    token_summary: Optional[dict] = None,
    review_model: str = MODEL_SONNET,
) -> Tuple[Optional[dict], Optional[str]]:
    """
    Run AI review for a prompt.
    Returns (result_dict, error_string).
    result_dict is None on error; error_string is None on success.

    Stores result in SQLite so repeated calls return cached value.
    NEVER raises — always returns (None, error_str) on failure.
    """
    if review_model not in VALID_MODELS:
        review_model = MODEL_SONNET

    if not prompt_text or not prompt_text.strip():
        return None, "Prompt text is empty — nothing to review"

    # Redact secrets before sending to any external API
    prompt_text = redact_secrets(prompt_text)

    try:
        client = _get_client()
    except (ImportError, ValueError) as e:
        return None, str(e)

    token_summary = token_summary or {}

    try:
        user_msg = _build_user_message(prompt_text, model_used, token_summary)

        response = client.messages.create(
            model=review_model,
            max_tokens=1024,
            system=[
                {
                    "type": "text",
                    "text": _RUBRIC,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": user_msg}],
        )

        raw_text = response.content[0].text if response.content else ""
        result = _parse_json_response(raw_text)

        # Validate required fields
        score = result.get("score")
        if not isinstance(score, int) or not (1 <= score <= 10):
            result["score"] = max(1, min(10, int(score or 5)))

        # Log real API usage to api_usage table (best-effort — never breaks review)
        try:
            from .db import get_conn, insert_api_usage  # noqa: PLC0415
            from .pricing import compute_turn_cost      # noqa: PLC0415
            usage = response.usage
            in_tok  = getattr(usage, "input_tokens", 0) or 0
            out_tok = getattr(usage, "output_tokens", 0) or 0
            cr_tok  = getattr(usage, "cache_read_input_tokens", 0) or 0
            cc_tok  = getattr(usage, "cache_creation_input_tokens", 0) or 0
            cost = compute_turn_cost(
                model=review_model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cache_read_input_tokens=cr_tok,
                ephemeral_5m_input_tokens=cc_tok,
            )
            _conn = get_conn()
            try:
                insert_api_usage(
                    _conn,
                    model=review_model,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cache_read_tokens=cr_tok,
                    cache_creation_tokens=cc_tok,
                    cost_usd=cost,
                    source="review",
                )
                _conn.commit()
            finally:
                _conn.close()
        except Exception as _log_err:  # noqa: BLE001
            logger.warning("api_usage logging failed (non-fatal): %s", _log_err)

        # Persist to DB
        _save_review(prompt_uuid, review_model, result, raw_text)
        return result, None

    except json.JSONDecodeError as e:
        return None, f"AI returned non-JSON response: {e}"
    except Exception as e:  # noqa: BLE001
        logger.error("Review call failed for %s: %s", prompt_uuid, e)
        return None, f"Review failed: {e}"


def score_draft_text(
    prompt_text: str,
    review_model: str = MODEL_SONNET,
) -> tuple[Optional[dict], Optional[str]]:
    """
    Run AI review on arbitrary draft text without persisting to the database.
    Returns (result_dict, error_string). result_dict is None on error.
    Caller is responsible for redacting secrets before passing prompt_text.
    """
    if review_model not in VALID_MODELS:
        review_model = MODEL_SONNET

    if not prompt_text or not prompt_text.strip():
        return None, "Prompt text is empty"

    try:
        client = _get_client()
    except (ImportError, ValueError) as e:
        return None, str(e)

    try:
        user_msg = _build_user_message(prompt_text, None, {})

        response = client.messages.create(
            model=review_model,
            max_tokens=1024,
            system=[
                {
                    "type": "text",
                    "text": _RUBRIC,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": user_msg}],
        )

        raw_text = response.content[0].text if response.content else ""
        result = _parse_json_response(raw_text)

        score = result.get("score")
        if not isinstance(score, int) or not (1 <= score <= 10):
            result["score"] = max(1, min(10, int(score or 5)))

        # Log real API usage (best-effort)
        try:
            from .db import get_conn as _get_conn, insert_api_usage  # noqa: PLC0415
            from .pricing import compute_turn_cost  # noqa: PLC0415
            usage = response.usage
            in_tok = getattr(usage, "input_tokens", 0) or 0
            out_tok = getattr(usage, "output_tokens", 0) or 0
            cr_tok  = getattr(usage, "cache_read_input_tokens", 0) or 0
            cc_tok  = getattr(usage, "cache_creation_input_tokens", 0) or 0
            cost = compute_turn_cost(
                model=review_model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cache_read_input_tokens=cr_tok,
                ephemeral_5m_input_tokens=cc_tok,
            )
            _conn = _get_conn()
            try:
                insert_api_usage(
                    _conn,
                    model=review_model,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cache_read_tokens=cr_tok,
                    cache_creation_tokens=cc_tok,
                    cost_usd=cost,
                    source="score_draft",
                )
                _conn.commit()
            finally:
                _conn.close()
        except Exception as _log_err:  # noqa: BLE001
            logger.warning("api_usage logging failed (non-fatal): %s", _log_err)

        return result, None

    except json.JSONDecodeError as e:
        return None, f"AI returned non-JSON response: {e}"
    except Exception as e:  # noqa: BLE001
        logger.error("score_draft_text failed: %s", e)
        return None, f"Review failed: {e}"


def _save_review(prompt_uuid: str, model_used: str, result: dict, raw_response: str):
    """Persist review result to SQLite."""
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO reviews (
                prompt_uuid, model_used, score, verdict, cost_efficiency,
                issues, rewrite_suggestions, claude_code_tips, syntax_hints,
                created_at, raw_response
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(prompt_uuid) DO UPDATE SET
                model_used = excluded.model_used,
                score = excluded.score,
                verdict = excluded.verdict,
                cost_efficiency = excluded.cost_efficiency,
                issues = excluded.issues,
                rewrite_suggestions = excluded.rewrite_suggestions,
                claude_code_tips = excluded.claude_code_tips,
                syntax_hints = excluded.syntax_hints,
                created_at = excluded.created_at,
                raw_response = excluded.raw_response
            """,
            (
                prompt_uuid,
                model_used,
                result.get("score"),
                result.get("verdict"),
                result.get("cost_efficiency"),
                json.dumps(result.get("issues", [])),
                json.dumps(result.get("rewrite_suggestions", [])),
                json.dumps(result.get("claude_code_tips", [])),
                json.dumps(result.get("syntax_hints", [])),
                datetime.now(timezone.utc).isoformat(),
                raw_response,
            ),
        )
        # Update prompts.review_id
        review_row = conn.execute(
            "SELECT id FROM reviews WHERE prompt_uuid = ?", (prompt_uuid,)
        ).fetchone()
        if review_row:
            conn.execute(
                "UPDATE prompts SET review_id = ? WHERE prompt_uuid = ?",
                (review_row["id"], prompt_uuid),
            )
        conn.commit()
        logger.info("Saved review for prompt %s (score=%s)", prompt_uuid, result.get("score"))
    except Exception as e:  # noqa: BLE001
        logger.error("Failed to save review for %s: %s", prompt_uuid, e)
    finally:
        conn.close()
