from __future__ import annotations

from repo_audit.snapshot import Snapshot
from repo_audit.tools import run_tool


def test_finds_matches_with_line_numbers(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "search", {"pattern": "AKIA"})
    assert result.ok
    assert result.data["matches"] == [
        {"path": "config.py", "line": 1, "text": 'AWS_KEY = "AKIAIOSFODNN7EXAMPLE"'}
    ]


def test_glob_filter(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "search", {"pattern": "def ", "glob": "*.py"})
    paths = {match["path"] for match in result.data["matches"]}
    assert paths == {"src/app.py", "src/util.py", "tests/test_app.py"}


def test_invalid_regex_is_a_failed_result(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "search", {"pattern": "(["})
    assert result.ok is False
    assert "invalid regular expression" in result.error


def test_case_sensitivity(snapshot: Snapshot) -> None:
    assert run_tool(snapshot, "search", {"pattern": "DEMO"}).data["matches"] == []
    insensitive = run_tool(snapshot, "search", {"pattern": "DEMO", "ignore_case": True})
    assert insensitive.data["matches"]


def test_binary_files_are_skipped(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "search", {"pattern": "PNG"})
    assert all(match["path"] != "assets/logo.bin" for match in result.data["matches"])


def test_max_results_truncates(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "search", {"pattern": "e", "max_results": 2})
    assert result.truncated is True
    assert len(result.data["matches"]) == 2


def test_reports_scan_volume(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "search", {"pattern": "def"})
    assert result.data["files_scanned"] > 0
    assert result.data["bytes_scanned"] > 0
