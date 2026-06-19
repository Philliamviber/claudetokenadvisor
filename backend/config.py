"""
Configuration for ClaudeTokenAdvisor.
All settings can be overridden via environment variables or the settings API.
"""
import os
import json
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ── Paths ────────────────────────────────────────────────────────────────────
def _default_claude_dir() -> Path:
    """Resolve the default ~/.claude directory cross-platform."""
    return Path.home() / ".claude"


REPO_ROOT = Path(__file__).parent.parent
PRICING_PATH = REPO_ROOT / "pricing.json"
DB_PATH = REPO_ROOT / "advisor.db"

# ── Runtime settings (mutable via PUT /settings) ─────────────────────────────
class Settings:
    def __init__(self):
        self.claude_data_dir: Path = Path(
            os.environ.get("CLAUDE_DATA_DIR", str(_default_claude_dir()))
        )
        self.anthropic_api_key: Optional[str] = os.environ.get("ANTHROPIC_API_KEY")
        self.plan_tier: str = os.environ.get("PLAN_TIER", "auto")
        # caps override — None means auto-detect from shipped table
        self.cap_5h_tokens: Optional[int] = None
        self.cap_weekly_tokens: Optional[int] = None

    @property
    def projects_dir(self) -> Path:
        return self.claude_data_dir / "projects"

    @property
    def claude_json_path(self) -> Path:
        return self.claude_data_dir.parent / ".claude.json"

    def has_api_key(self) -> bool:
        return bool(self.anthropic_api_key)

    def to_dict(self) -> dict:
        return {
            "claude_data_dir": str(self.claude_data_dir),
            "plan_tier": self.plan_tier,
            "cap_5h_tokens": self.cap_5h_tokens,
            "cap_weekly_tokens": self.cap_weekly_tokens,
            "has_api_key": self.has_api_key(),
        }

    def update(self, data: dict):
        if "claude_data_dir" in data:
            self.claude_data_dir = Path(data["claude_data_dir"])
        if "plan_tier" in data:
            self.plan_tier = data["plan_tier"]
        if "cap_5h_tokens" in data:
            self.cap_5h_tokens = data["cap_5h_tokens"]
        if "cap_weekly_tokens" in data:
            self.cap_weekly_tokens = data["cap_weekly_tokens"]
        if "anthropic_api_key" in data and data["anthropic_api_key"]:
            self.anthropic_api_key = data["anthropic_api_key"]


# Singleton
settings = Settings()


def load_pricing() -> dict:
    """Load pricing.json and return the models dict."""
    with open(PRICING_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("models", {})
