from __future__ import annotations

from pathlib import Path

from repo_audit.scanners import lockfile
from repo_audit.snapshot import Snapshot
from support.factory import build_clean_repo, build_dirty_repo, build_minimal, write_file


def rules(root: Path) -> set[str]:
    return {candidate.rule for candidate in lockfile.scan(Snapshot(root)).candidates}


def test_flags_manifest_without_lockfile(tmp_path: Path) -> None:
    assert "lockfile.pyproject.toml.unlocked" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_lockfile_next_to_manifest_is_fine(tmp_path: Path) -> None:
    assert rules(build_clean_repo(tmp_path / "clean")) == set()


def test_flags_orphan_lockfile(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    write_file(root, "uv.lock", "version = 1\n")
    assert "lockfile.orphan" in rules(root)


def test_manifest_without_any_lockfile_reports_once(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    write_file(root, "pyproject.toml", '[project]\nname = "x"\ndependencies = ["a==1"]\n')
    report = lockfile.scan(Snapshot(root))
    assert len(report.candidates) == 1
    assert report.candidates[0].path == "pyproject.toml"
