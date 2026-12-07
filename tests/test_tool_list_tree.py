from __future__ import annotations

from repo_audit.snapshot import Snapshot
from repo_audit.tools import run_tool


def test_depth_one_lists_only_top_level(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "list_tree", {"depth": 1})
    paths = [entry["path"] for entry in result.data["entries"]]
    assert "README.md" in paths
    assert "src/app.py" not in paths
    assert "assets/logo.bin" not in paths


def test_prefix_filters(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "list_tree", {"prefix": "src", "depth": 3})
    paths = [entry["path"] for entry in result.data["entries"]]
    assert paths == ["src/app.py", "src/util.py"]


def test_limit_truncates(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "list_tree", {"depth": 4, "limit": 1})
    assert result.truncated is True
    assert len(result.data["entries"]) == 1


def test_total_files_is_always_reported(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "list_tree", {})
    assert result.data["total_files"] == len(snapshot)


def test_results_are_always_flagged_untrusted(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "list_tree", {})
    assert result.untrusted is True
    assert "untrusted" in result.note
