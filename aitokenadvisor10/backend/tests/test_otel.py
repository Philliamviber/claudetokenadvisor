"""Unit tests for the Prometheus text parser used by the OTEL source."""
from app.sources import otel


SAMPLE = """\
# HELP claude_code_token_usage_total Number of tokens used
# TYPE claude_code_token_usage_total counter
claude_code_token_usage_total{type="input",model="claude-opus-4-8"} 1234
claude_code_token_usage_total{type="output",model="claude-opus-4-8"} 56
claude_code_cost_usage_total{model="claude-opus-4-8"} 0.42
other_metric_total{foo="bar"} 99
claude_code_session_count_total 3
"""


def test_parse_filters_prefix():
    rows = otel.parse_prometheus(SAMPLE)
    names = {r["metric_name"] for r in rows}
    assert "claude_code_token_usage_total" in names
    assert "other_metric_total" not in names
    assert "claude_code_session_count_total" in names


def test_parse_labels_and_values():
    rows = otel.parse_prometheus(SAMPLE)
    by = {(r["metric_name"], r["labels"].get("type")): r["value"] for r in rows}
    assert by[("claude_code_token_usage_total", "input")] == 1234.0
    assert by[("claude_code_token_usage_total", "output")] == 56.0


def test_parse_no_labels():
    rows = otel.parse_prometheus(SAMPLE)
    session = [r for r in rows if r["metric_name"] == "claude_code_session_count_total"][0]
    assert session["value"] == 3.0
    assert session["labels"] == {}
