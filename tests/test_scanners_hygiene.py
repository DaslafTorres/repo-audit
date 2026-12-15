from __future__ import annotations

from pathlib import Path

from repo_audit.scanners import hygiene
from repo_audit.snapshot import Snapshot
from support.factory import build_dirty_repo, build_minimal, write_file


def rules(root: Path) -> set[str]:
    return {candidate.rule for candidate in hygiene.scan(Snapshot(root)).candidates}


def test_flags_committed_env_file(tmp_path: Path) -> None:
    assert "hygiene.env_committed" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_flags_missing_gitignore(tmp_path: Path) -> None:
    assert "hygiene.no_gitignore" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_flags_gitignore_without_env_rule(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    write_file(root, ".gitignore", "*.pyc\n")
    assert "hygiene.env_not_ignored" in rules(root)


def test_flags_missing_readme(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    write_file(root, "src/app.py", "def main():\n    return 1\n")
    assert "hygiene.no_readme" in rules(root)


def test_flags_committed_cache_directory(tmp_path: Path) -> None:
    assert "hygiene.generated_dir_committed" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_flags_large_file_above_the_read_cap(tmp_path: Path) -> None:
    from repo_audit.evidence import check_evidence

    root = build_minimal(tmp_path / "repo")
    write_file(root, "data/dump.csv", "id,payload\n" + "x" * 1_200_000)
    snapshot = Snapshot(root)

    candidates = [
        candidate
        for candidate in hygiene.scan(snapshot).candidates
        if candidate.rule == "hygiene.large_file"
    ]

    assert candidates, "a file above 1 MB must be reported even when it cannot be read whole"
    assert check_evidence(candidates[0].to_finding(), snapshot).ok is True


def test_flags_os_metadata_file(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    write_file(root, ".DS_Store", "junk")
    assert "hygiene.os_file_committed" in rules(root)


def test_clean_repository_has_no_hygiene_candidates(tmp_path: Path) -> None:
    from support.factory import build_clean_repo

    assert hygiene.scan(Snapshot(build_clean_repo(tmp_path / "clean"))).candidates == []
