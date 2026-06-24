"""
Secret redaction utilities.
Used by both the DB storage path (parser) and the review-send path (reviewer).
PR16 will extend this to commands/errors.
"""
import re
from typing import Optional

_PATTERNS = [
    # Anthropic API keys (SEC-3 guard)
    (re.compile(r'sk-ant-[A-Za-z0-9\-_]{10,}'), '[REDACTED:sk-ant]'),
    # GitHub personal access tokens
    (re.compile(r'ghp_[A-Za-z0-9]{36,}'), '[REDACTED:ghp]'),
]


def redact_secrets(text: Optional[str]) -> Optional[str]:
    """Return text with known secret patterns replaced by safe placeholders.

    Applies to both user_text stored in the DB and prompt text sent to the AI
    reviewer.  Returns None unchanged.
    """
    if not text:
        return text
    for pattern, placeholder in _PATTERNS:
        text = pattern.sub(placeholder, text)
    return text
