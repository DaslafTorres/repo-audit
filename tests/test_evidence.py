from __future__ import annotations

from typing import Any

from repo_audit.evidence import check_evidence, normalize_whitespace, redact
from repo_audit.models import Finding
from repo_audit.snapshot import Snapshot


def make_finding(**overrides: Any) -> Finding:
    data: dict[str, Any] = {
        "category": "secrets",
        "severity": "critical",
        "title": "Hardcoded AWS access key",
        "path": "config.py",
        "line_start": 1,
        "line_end": 1,
        "snippet": 'AWS_KEY = "AKIAIOSFODNN7EXAMPLE"',
        "recommendation": "Move the key to an environment variable and rotate it.",
    }
    data.update(overrides)
    return Finding(**data)


def test_valid_finding_is_accepted(snapshot: Snapshot) -> None:
    check = check_evidence(make_finding(), snapshot)
    assert check.ok is True
    assert check.reason is None
    assert "[REDACTED]" in check.cited_text


def test_unknown_path_is_rejected(snapshot: Snapshot) -> None:
    check = check_evidence(make_finding(path="nope.py"), snapshot)
    assert check.ok is False
    assert "not found" in check.reason


def test_line_range_outside_file_is_rejected(snapshot: Snapshot) -> None:
    check = check_evidence(make_finding(line_end=99), snapshot)
    assert check.ok is False
    assert "outside the file" in check.reason


def test_snippet_mismatch_is_rejected(snapshot: Snapshot) -> None:
    check = check_evidence(make_finding(snippet="something else entirely"), snapshot)
    assert check.ok is False
    assert "does not appear" in check.reason


def test_whitespace_differences_are_tolerated(snapshot: Snapshot) -> None:
    check = check_evidence(
        make_finding(snippet='AWS_KEY   =    "AKIAIOSFODNN7EXAMPLE"'),
        snapshot,
    )
    assert check.ok is True


def test_redaction_removes_keys_but_keeps_hex_digests() -> None:
    text = (
        "sha 0123456789abcdef0123456789abcdef01234567 "
        "and sk-abcdefghijklmnop123456 and ghp_abcdefghijklmnopqrstuvwxyz0123456789"
    )
    redacted = redact(text)
    assert "0123456789abcdef0123456789abcdef01234567" in redacted
    assert "sk-abcdefghijklmnop123456" not in redacted
    assert "ghp_abcdefghijklmnopqrstuvwxyz0123456789" not in redacted


def test_redaction_handles_private_key_blocks() -> None:
    assert "[REDACTED]" in redact("-----BEGIN RSA PRIVATE KEY-----")


def test_normalize_whitespace() -> None:
    assert normalize_whitespace("  a \n\t b  ") == "a b"
