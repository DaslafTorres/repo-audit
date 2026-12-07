from __future__ import annotations

from pathlib import Path

from repo_audit.snapshot import Snapshot
from repo_audit.tools import run_tool
from support.factory import build_minimal, init_git_repo


def test_not_a_repository_is_a_failed_result(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "git_info", {})
    assert result.ok is False
    assert "not a git repository" in result.error


def test_reads_head_branch_and_file_count(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "gitrepo")
    init_git_repo(root)

    result = run_tool(Snapshot(root), "git_info", {})
    assert result.ok
    assert len(result.data["head"]) == 40
    assert result.data["branch"] == "main"
    assert result.data["detached"] is False
    assert result.data["tracked_files"] >= 5
    assert result.data["commit_date"]
