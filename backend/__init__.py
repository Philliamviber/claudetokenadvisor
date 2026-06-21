"""
ClaudeTokenAdvisor backend package.

Modules:
  config    — environment settings and pricing.json loader
  db        — SQLite schema and idempotent upsert functions
  parser    — walks JSONL transcripts and emits normalized event dicts
  sessions  — groups events into prompts, CC sessions, and 5-hour windows
  pricing   — notional cost computation from pricing.json rates
  limits    — plan tier detection and token cap table
  reviewer  — on-demand AI advisory scoring via the Anthropic SDK
  export    — CSV export for windows, sessions, and prompts
  api       — FastAPI application and route definitions

Entry point (run from repo root):
  uvicorn backend.api:app --reload --port 8000
"""
