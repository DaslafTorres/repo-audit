from __future__ import annotations

from pathlib import Path

from repo_audit.scanners import tests
from repo_audit.snapshot import Snapshot
from support.factory import build_clean_repo, build_minimal, write_file


def rules(root: Path) -> set[str]:
    return {candidate.rule for candidate in tests.scan(Snapshot(root)).candidates}


def test_flags_source_without_tests(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    write_file(root, "src/app.py", "def main():\n    return 1\n")
    assert "tests.none" in rules(root)


def test_flags_test_files_without_command(tmp_path: Path) -> None:
    # build_minimal has tests/ but no manifest declaring how to run them.
    assert "tests.no_command" in rules(build_minimal(tmp_path / "repo"))


def test_clean_repository_has_no_test_candidates(tmp_path: Path) -> None:
    assert tests.scan(Snapshot(build_clean_repo(tmp_path / "clean"))).candidates == []
