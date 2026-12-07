from __future__ import annotations

from repo_audit.snapshot import Snapshot
from repo_audit.tools import run_tool


def test_reports_size_lines_and_hash(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "file_metadata", {"path": "src/app.py"})
    assert result.ok
    data = result.data
    assert data["exists"] is True
    assert data["size"] > 0
    assert data["lines"] == 2
    assert len(data["sha256"]) == 64
    assert data["binary"] is False


def test_binary_file_has_no_line_count(snapshot: Snapshot) -> None:
    data = run_tool(snapshot, "file_metadata", {"path": "assets/logo.bin"}).data
    assert data["binary"] is True
    assert data["lines"] is None


def test_missing_path_reports_not_exists(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "file_metadata", {"path": "nope.txt"})
    assert result.ok
    assert result.data["exists"] is False


def test_metadata_matches_read_bytes(snapshot: Snapshot) -> None:
    data = run_tool(snapshot, "file_metadata", {"path": "README.md"}).data
    assert data["size"] == len(snapshot.read_bytes("README.md"))
