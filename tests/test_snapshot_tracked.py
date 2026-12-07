from __future__ import annotations

from pathlib import Path

from repo_audit.snapshot import Snapshot
from support.factory import build_minimal, init_git_repo, write_file


def test_tracked_only_ignores_uncommitted_artifacts(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    init_git_repo(root)
    write_file(root, ".env", "SECRET=only-on-disk\n")
    write_file(root, ".venv/lib/site.py", "installed = True\n")

    snapshot = Snapshot(root, tracked_only=True)

    assert ".env" not in snapshot
    assert ".venv/lib/site.py" not in snapshot
    assert "src/app.py" in snapshot
    assert snapshot.git_tracked_paths() is not None


def test_full_snapshot_still_sees_untracked_files(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    init_git_repo(root)
    write_file(root, ".env", "SECRET=only-on-disk\n")

    assert ".env" in Snapshot(root)


def test_tracked_only_falls_back_without_git(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    snapshot = Snapshot(root, tracked_only=True)

    assert "src/app.py" in snapshot
    assert snapshot.git_tracked_paths() is None
