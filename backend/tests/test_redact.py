"""
Tests for PR6: secret redaction + data minimization.

Acceptance criteria:
- Each secret pattern (sk-ant-, ghp_) masked with a test.
- Non-secret text unchanged.
- Reviewer path uses redacted form (verified via mock).
- grep-equivalent test: no sk-ant- literal in any DB table after ingest.
"""
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from backend.redact import redact_secrets


# ---------------------------------------------------------------------------
# Unit tests for redact_secrets()
# ---------------------------------------------------------------------------

class TestRedactSecrets:
    def test_sk_ant_key_is_redacted(self):
        text = "here is my key: sk-ant-api03-abc123DEFghijklmnop"
        result = redact_secrets(text)
        assert "sk-ant-" not in result
        assert "[REDACTED:sk-ant]" in result

    def test_ghp_token_is_redacted(self):
        # GitHub PAT: ghp_ followed by 36+ alphanumeric chars
        token = "ghp_" + "A" * 36
        text = f"export GH_TOKEN={token}"
        result = redact_secrets(text)
        assert "ghp_" not in result
        assert "[REDACTED:ghp]" in result

    def test_non_secret_text_unchanged(self):
        text = "This is a normal prompt with no secrets."
        assert redact_secrets(text) == text

    def test_none_returns_none(self):
        assert redact_secrets(None) is None

    def test_empty_string_unchanged(self):
        assert redact_secrets("") == ""

    def test_multiple_secrets_all_redacted(self):
        sk = "sk-ant-api03-" + "x" * 20
        gh = "ghp_" + "B" * 40
        text = f"key1={sk} key2={gh}"
        result = redact_secrets(text)
        assert "sk-ant-" not in result
        assert "ghp_" not in result
        assert result.count("[REDACTED:sk-ant]") == 1
        assert result.count("[REDACTED:ghp]") == 1

    def test_sk_ant_too_short_not_redacted(self):
        # Pattern requires 10+ chars after "sk-ant-"; 9 chars should NOT be redacted
        text = "sk-ant-short"  # only 5 chars after prefix
        result = redact_secrets(text)
        # Still contains sk-ant- because it's too short to match
        assert "sk-ant-short" in result

    def test_ghp_too_short_not_redacted(self):
        # ghp_ with fewer than 36 trailing chars should not match
        text = "ghp_tooshort"
        result = redact_secrets(text)
        assert "ghp_tooshort" in result

    def test_surrounding_text_preserved(self):
        sk = "sk-ant-api03-" + "z" * 15
        text = f"prefix {sk} suffix"
        result = redact_secrets(text)
        assert result.startswith("prefix ")
        assert result.endswith(" suffix")


# ---------------------------------------------------------------------------
# Reviewer path: secrets are redacted before sending to AI
# ---------------------------------------------------------------------------

class TestReviewerRedaction:
    def test_reviewer_redacts_prompt_before_api_call(self):
        """run_review must call _build_user_message with redacted text."""
        from backend.reviewer import run_review

        secret_key = "sk-ant-api03-" + "S" * 20
        prompt_with_secret = f"Please review my code. Key={secret_key}"

        captured_msg = {}

        def fake_build_user_message(prompt_text, model_used, token_summary):
            captured_msg["prompt"] = prompt_text
            return "mocked user message"

        fake_response = MagicMock()
        fake_response.content = [MagicMock(text='{"score":7,"verdict":"ok","cost_efficiency":"fine","issues":[],"rewrite_suggestions":[],"claude_code_tips":[],"syntax_hints":[]}')]

        fake_client = MagicMock()
        fake_client.messages.create.return_value = fake_response

        with patch("backend.reviewer._get_client", return_value=fake_client), \
             patch("backend.reviewer._build_user_message", side_effect=fake_build_user_message), \
             patch("backend.reviewer._save_review"):
            run_review(
                prompt_uuid="test-uuid",
                prompt_text=prompt_with_secret,
                review_model="claude-sonnet-4-6",
            )

        assert "sk-ant-" not in captured_msg.get("prompt", "")
        assert "[REDACTED:sk-ant]" in captured_msg.get("prompt", "")


# ---------------------------------------------------------------------------
# DB grep test: no sk-ant- literal survives ingest
# ---------------------------------------------------------------------------

class TestNoSecretsInDB:
    """Ensure that ingesting a JSONL line containing an API key does NOT
    store the raw key in any DB column."""

    def _make_event_line(self, secret: str) -> str:
        """Build a minimal JSONL user event whose text contains a secret."""
        obj = {
            "type": "user",
            "uuid": "test-secret-uuid",
            "sessionId": "sess-secret",
            "timestamp": "2026-01-01T00:00:00.000000+00:00",
            "message": {
                "role": "user",
                "content": f"My key is {secret} please help me",
            },
        }
        return json.dumps(obj)

    def _scan_db_for_pattern(self, db_path: Path, pattern: str) -> list[str]:
        """Return (table, column, value) tuples where pattern appears in any text column."""
        hits = []
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        try:
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()]
            for table in tables:
                if table.startswith("sqlite_"):
                    continue
                rows = conn.execute(f"SELECT * FROM {table}").fetchall()
                for row in rows:
                    for col in row.keys():
                        val = row[col]
                        if isinstance(val, str) and pattern in val:
                            hits.append(f"{table}.{col}={val[:80]!r}")
        finally:
            conn.close()
        return hits

    def test_sk_ant_key_not_stored_in_db(self, tmp_path):
        """Ingest a JSONL line containing an sk-ant- key; verify no literal survives in DB."""
        from backend.db import init_db, get_conn, DB_PATH
        import backend.config as cfg

        secret = "sk-ant-api03-" + "T" * 25

        # Write a minimal JSONL fixture
        projects_dir = tmp_path / "projects" / "my-session"
        projects_dir.mkdir(parents=True)
        jsonl_file = projects_dir / "session.jsonl"
        jsonl_file.write_text(self._make_event_line(secret) + "\n", encoding="utf-8")

        db_file = tmp_path / "test.db"

        # Temporarily redirect DB and CLAUDE_DATA_DIR
        original_db = cfg.DB_PATH
        original_dir = cfg.settings.claude_data_dir
        cfg.DB_PATH = db_file
        cfg.settings.claude_data_dir = tmp_path

        try:
            init_db()
            from backend.parser import parse_all
            parse_all()

            hits = self._scan_db_for_pattern(db_file, "sk-ant-")
            assert hits == [], (
                f"sk-ant- key literal found in DB after ingest: {hits}"
            )
        finally:
            cfg.DB_PATH = original_db
            cfg.settings.claude_data_dir = original_dir
