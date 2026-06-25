"""
Runtime configuration, read from environment (and .env in dev).

Settings that can be changed at runtime via the UI are persisted in the
`settings` SQLite table (see db.py) and layered on top of these env defaults,
so UI changes survive a restart — one of the gaps in the previous prototype.
"""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Source A — Admin Usage & Cost API
    anthropic_admin_key: str = ""
    admin_import_days: int = 30
    anthropic_base_url: str = "https://api.anthropic.com"

    # Source B — Claude Code OTEL (Prometheus scrape)
    otel_prometheus_url: str = "http://otel-collector:9464/metrics"

    # Source C — local transcripts
    claude_data_dir: str = "/data/claude"

    # App
    app_port: int = 8080
    database_path: str = "/data/db/advisor.db"
    auto_import_interval: int = 0  # seconds; 0 = manual only

    # Cap tracking (approximate; 0 hides the cap)
    cap_5h_window_tokens: int = 0
    cap_weekly_tokens: int = 0

    @property
    def admin_enabled(self) -> bool:
        return bool(self.anthropic_admin_key.strip())


settings = Settings()
