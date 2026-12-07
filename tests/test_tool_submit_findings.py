from __future__ import annotations

from typing import Any

from repo_audit.config import MAX_FINDINGS_PER_SUBMIT
from repo_audit.snapshot import Snapshot
from repo_audit.tools import run_tool

VALID: dict[str, Any] = {
    "category": "secrets",
    "severity": "critical",
    "title": "Hardcoded AWS access key",
    "path": "config.py",
    "line_start": 1,
    "line_end": 1,
    "snippet": 'AWS_KEY = "AKIAIOSFODNN7EXAMPLE"',
    "recommendation": "Move the key to an environment variable and rotate it.",
}


def test_accepts_valid_and_rejects_bad_path(snapshot: Snapshot) -> None:
    result = run_tool(
        snapshot,
        "submit_findings",
        {"findings": [VALID, {**VALID, "path": "nope.py"}]},
    )
    assert result.ok
    assert result.data["accepted_count"] == 1
    assert result.data["rejected_count"] == 1
    assert "not found" in result.data["rejected"][0]["reason"]


def test_schema_errors_are_reported(snapshot: Snapshot) -> None:
    broken = {key: value for key, value in VALID.items() if key != "severity"}
    result = run_tool(snapshot, "submit_findings", {"findings": [broken]})
    assert result.data["accepted_count"] == 0
    assert "severity" in result.data["rejected"][0]["reason"]


def test_invalid_severity_is_rejected(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "submit_findings", {"findings": [{**VALID, "severity": "spicy"}]})
    assert result.data["accepted_count"] == 0
    assert "spicy" in result.data["rejected"][0]["reason"]


def test_snippet_must_match_the_cited_lines(snapshot: Snapshot) -> None:
    result = run_tool(
        snapshot,
        "submit_findings",
        {"findings": [{**VALID, "snippet": "this text is not in the file"}]},
    )
    assert result.data["accepted_count"] == 0
    assert "does not appear" in result.data["rejected"][0]["reason"]


def test_too_many_findings_is_a_failed_call(snapshot: Snapshot) -> None:
    findings = [VALID] * (MAX_FINDINGS_PER_SUBMIT + 1)
    result = run_tool(snapshot, "submit_findings", {"findings": findings})
    assert result.ok is False
    assert "too many" in result.error


def test_empty_list_is_a_failed_call(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "submit_findings", {"findings": []})
    assert result.ok is False


def test_accepted_snippet_is_redacted(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "submit_findings", {"findings": [VALID]})
    accepted = result.data["accepted"][0]
    assert accepted["finding"]["snippet"] == 'AWS_KEY = "[REDACTED]"'
    assert "[REDACTED]" in accepted["cited_text"]
