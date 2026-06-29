"""
FR-014: Prompt boilerplate deduplication advisor tests.

Acceptance:
- A block repeated in N prompts is detected with occurrences == N and
  a positive repeated_token_count.
- GET /advisor/boilerplate returns ranked sections each with a concrete
  move_to suggestion and an estimated_saving_usd value.
- Sections unique to one prompt are not returned.
- Short sections (< 60 chars) are ignored.
"""
from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

import backend.db as db_module
from backend.db import init_db
from backend.dedup import find_repeated_sections, _split_sections, _hash_section, _normalize


# ---------------------------------------------------------------------------
# Helpers: minimal in-memory schema
# ---------------------------------------------------------------------------

_PROMPTS_DDL = """
CREATE TABLE IF NOT EXISTS prompts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt_uuid TEXT NOT NULL UNIQUE,
    session_id  TEXT NOT NULL DEFAULT 'sess',
    timestamp   TEXT NOT NULL DEFAULT '2026-01-01T00:00:00',
    user_text   TEXT,
    model       TEXT,
    total_input_tokens          INTEGER DEFAULT 0,
    total_output_tokens         INTEGER DEFAULT 0,
    total_cache_read_tokens     INTEGER DEFAULT 0,
    total_cache_write_5m_tokens INTEGER DEFAULT 0,
    total_cache_write_1h_tokens INTEGER DEFAULT 0,
    subagent_input_tokens       INTEGER DEFAULT 0,
    subagent_output_tokens      INTEGER DEFAULT 0,
    has_subagents               INTEGER DEFAULT 0,
    subagent_fanout             INTEGER DEFAULT 0,
    notional_cost               REAL,
    review_id                   INTEGER,
    quality                     TEXT
);
CREATE TABLE IF NOT EXISTS recommendations (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id       TEXT,
    created_at       TEXT,
    severity         TEXT,
    type             TEXT,
    message          TEXT,
    reason           TEXT,
    evidence         TEXT,
    suggested_action TEXT,
    estimated_benefit TEXT,
    acknowledged     INTEGER DEFAULT 0
);
"""

_BOILERPLATE = (
    "You are implementing exactly ONE pull request scope for the project "
    "ClaudeTokenAdvisor. Read only what you need and do not re-derive the "
    "whole design. Token efficiency is a hard requirement for all agents."
)

assert len(_BOILERPLATE) >= 60, "Fixture boilerplate too short"


def _make_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(_PROMPTS_DDL)
    conn.commit()
    return conn


def _insert_prompt(conn, uuid: str, text: str) -> None:
    conn.execute(
        "INSERT INTO prompts (prompt_uuid, user_text) VALUES (?, ?)",
        (uuid, text),
    )


# ---------------------------------------------------------------------------
# Unit: _split_sections
# ---------------------------------------------------------------------------

class TestSplitSections:
    def test_blank_line_split(self):
        text = (
            "Section one contains enough characters to pass the minimum length filter.\n\n"
            "Section two also contains enough characters to pass the minimum length filter."
        )
        parts = _split_sections(text)
        assert len(parts) == 2

    def test_markdown_header_split(self):
        text = (
            "# Header One\nSome content here that is definitely long enough to pass the 60-char filter.\n\n"
            "## Header Two\nMore content here that is also definitely long enough to pass the filter."
        )
        parts = _split_sections(text)
        assert len(parts) >= 2

    def test_short_sections_filtered(self):
        text = "Short.\n\nAnother short one.\n\n" + "A" * 80
        parts = _split_sections(text)
        assert all(len(p) >= 60 for p in parts)


# ---------------------------------------------------------------------------
# Unit: find_repeated_sections
# ---------------------------------------------------------------------------

class TestFindRepeatedSections:
    def test_repeated_block_detected_with_correct_occurrences(self):
        """Core acceptance: N prompts with same block → occurrences == N."""
        conn = _make_conn()
        N = 4
        for i in range(N):
            text = f"Unique intro {i}: some unique stuff here.\n\n{_BOILERPLATE}\n\nUnique outro {i}."
            _insert_prompt(conn, f"p{i}", text)
        conn.commit()

        results = find_repeated_sections(conn)
        hashes = {r["hash"] for r in results}

        # Find the entry matching our boilerplate
        norm = _normalize(_BOILERPLATE)
        target_hash = _hash_section(norm)
        assert target_hash in hashes, f"Boilerplate hash {target_hash} not in {hashes}"

        entry = next(r for r in results if r["hash"] == target_hash)
        assert entry["occurrences"] == N
        assert entry["repeated_token_count"] > 0

    def test_unique_section_not_returned(self):
        """A section appearing in only one prompt is not flagged."""
        conn = _make_conn()
        _insert_prompt(conn, "p0", _BOILERPLATE + "\n\nUnique section only here never again.")
        _insert_prompt(conn, "p1", _BOILERPLATE + "\n\nDifferent unique section that never repeats.")
        conn.commit()

        results = find_repeated_sections(conn)
        for r in results:
            assert r["occurrences"] >= 2

    def test_move_to_suggestion_present(self):
        conn = _make_conn()
        for i in range(3):
            _insert_prompt(conn, f"p{i}", f"Unique {i}\n\n{_BOILERPLATE}")
        conn.commit()

        results = find_repeated_sections(conn)
        assert len(results) > 0
        for r in results:
            assert r["move_to"] in ("CLAUDE.md", "plan.md", "shared prompt prefix")

    def test_results_sorted_by_saving_descending(self):
        """Sections with more occurrences / larger content appear first."""
        long_block = "X" * 300
        short_block = "Y" * 80

        conn = _make_conn()
        for i in range(5):
            _insert_prompt(conn, f"p{i}", f"intro {i}\n\n{long_block}\n\nunique {i}")
        for i in range(2):
            _insert_prompt(conn, f"q{i}", f"intro q{i}\n\n{short_block}\n\nunique q{i}")
        conn.commit()

        results = find_repeated_sections(conn, min_occurrences=2)
        savings = [r["estimated_saving_tokens"] for r in results]
        assert savings == sorted(savings, reverse=True)

    def test_empty_db_returns_empty(self):
        conn = _make_conn()
        assert find_repeated_sections(conn) == []

    def test_estimated_saving_usd_positive(self):
        conn = _make_conn()
        for i in range(3):
            _insert_prompt(conn, f"p{i}", f"unique {i}\n\n{_BOILERPLATE}")
        conn.commit()

        results = find_repeated_sections(conn)
        for r in results:
            assert r["estimated_saving_usd"] >= 0.0
        # At least one result should have a positive saving
        assert any(r["estimated_saving_usd"] > 0 for r in results)

    def test_within_prompt_dedup(self):
        """Same section twice in one prompt counts as only one occurrence for that prompt."""
        conn = _make_conn()
        doubled = _BOILERPLATE + "\n\n" + _BOILERPLATE
        _insert_prompt(conn, "p0", doubled)
        _insert_prompt(conn, "p1", _BOILERPLATE + "\n\nunique content here in second prompt.")
        conn.commit()

        results = find_repeated_sections(conn)
        norm = _normalize(_BOILERPLATE)
        target_hash = _hash_section(norm)
        entry = next((r for r in results if r["hash"] == target_hash), None)
        if entry:
            assert entry["occurrences"] == 2

    def test_min_occurrences_filter(self):
        """min_occurrences=3 excludes sections appearing only twice."""
        conn = _make_conn()
        block2 = "B" * 100
        block3 = "C" * 100
        for i in range(2):
            _insert_prompt(conn, f"b{i}", f"unique {i}\n\n{block2}")
        for i in range(3):
            _insert_prompt(conn, f"c{i}", f"other {i}\n\n{block3}")
        conn.commit()

        results = find_repeated_sections(conn, min_occurrences=3)
        assert all(r["occurrences"] >= 3 for r in results)


# ---------------------------------------------------------------------------
# Integration: TestClient
# ---------------------------------------------------------------------------

@pytest.fixture()
def tmp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_dedup.db"
    monkeypatch.setattr(db_module, "DB_PATH", db_path)
    init_db()
    yield db_path


@pytest.fixture()
def client(tmp_db):
    from backend.api import app

    @asynccontextmanager
    async def noop_lifespan(a):
        yield

    app.router.lifespan_context = noop_lifespan
    return TestClient(app, raise_server_exceptions=True)


def _seed_boilerplate(tmp_db, n: int = 4) -> None:
    import sqlite3 as _sqlite3
    conn = _sqlite3.connect(str(tmp_db))
    conn.row_factory = _sqlite3.Row
    for i in range(n):
        conn.execute(
            "INSERT INTO prompts (prompt_uuid, session_id, timestamp, user_text) VALUES (?, 'sess', '2026-01-01', ?)",
            (f"p{i}", f"Unique section {i} for this prompt only.\n\n{_BOILERPLATE}\n\nAnother unique bit {i}."),
        )
    conn.commit()
    conn.close()


class TestBoilerplateAPI:
    def test_endpoint_200(self, tmp_db, client):
        _seed_boilerplate(tmp_db, 4)
        r = client.get("/advisor/boilerplate", params={"emit_recommendation": False})
        assert r.status_code == 200

    def test_sections_returned(self, tmp_db, client):
        _seed_boilerplate(tmp_db, 4)
        body = client.get("/advisor/boilerplate", params={"emit_recommendation": False}).json()
        assert "sections" in body
        assert body["count"] == len(body["sections"])
        assert body["count"] > 0

    def test_each_section_has_required_fields(self, tmp_db, client):
        _seed_boilerplate(tmp_db, 3)
        body = client.get("/advisor/boilerplate", params={"emit_recommendation": False}).json()
        for sec in body["sections"]:
            assert "hash" in sec
            assert "occurrences" in sec
            assert "repeated_token_count" in sec
            assert "move_to" in sec
            assert "estimated_saving_tokens" in sec
            assert "estimated_saving_usd" in sec

    def test_occurrences_equals_n(self, tmp_db, client):
        N = 5
        _seed_boilerplate(tmp_db, N)
        body = client.get("/advisor/boilerplate", params={"emit_recommendation": False}).json()
        # The boilerplate block must appear exactly N times
        assert any(s["occurrences"] == N for s in body["sections"])

    def test_repeated_token_count_positive(self, tmp_db, client):
        _seed_boilerplate(tmp_db, 3)
        body = client.get("/advisor/boilerplate", params={"emit_recommendation": False}).json()
        for sec in body["sections"]:
            assert sec["repeated_token_count"] > 0

    def test_move_to_is_valid(self, tmp_db, client):
        _seed_boilerplate(tmp_db, 3)
        body = client.get("/advisor/boilerplate", params={"emit_recommendation": False}).json()
        valid_targets = {"CLAUDE.md", "plan.md", "shared prompt prefix"}
        for sec in body["sections"]:
            assert sec["move_to"] in valid_targets

    def test_ranked_by_saving_descending(self, tmp_db, client):
        _seed_boilerplate(tmp_db, 4)
        body = client.get("/advisor/boilerplate", params={"emit_recommendation": False}).json()
        savings = [s["estimated_saving_tokens"] for s in body["sections"]]
        assert savings == sorted(savings, reverse=True)

    def test_empty_db_returns_empty_sections(self, tmp_db, client):
        body = client.get("/advisor/boilerplate", params={"emit_recommendation": False}).json()
        assert body["sections"] == []
        assert body["count"] == 0

    def test_savings_aggregate_present(self, tmp_db, client):
        _seed_boilerplate(tmp_db, 3)
        body = client.get("/advisor/boilerplate", params={"emit_recommendation": False}).json()
        assert "total_estimated_saving_tokens" in body
        assert "total_estimated_saving_usd" in body
        assert body["total_estimated_saving_tokens"] >= 0

    def test_note_field_present(self, tmp_db, client):
        body = client.get("/advisor/boilerplate", params={"emit_recommendation": False}).json()
        assert "note" in body
