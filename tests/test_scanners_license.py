from __future__ import annotations

from pathlib import Path

from repo_audit.scanners import license
from repo_audit.snapshot import Snapshot
from support.factory import (
    MIT_LICENSE,
    build_dirty_repo,
    build_minimal,
    write_file,
)


def rules(root: Path) -> set[str]:
    return {candidate.rule for candidate in license.scan(Snapshot(root)).candidates}


def test_flags_missing_license_file(tmp_path: Path) -> None:
    assert "license.no_file" in rules(build_minimal(tmp_path / "repo"))


def test_flags_declared_license_that_differs_from_file(tmp_path: Path) -> None:
    # The dirty fixture declares MIT in pyproject.toml but ships the GPL text.
    assert "license.mismatch" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_flags_license_file_not_declared(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    write_file(root, "LICENSE", MIT_LICENSE)
    assert "license.not_declared" in rules(root)


def test_matching_license_has_no_candidates(tmp_path: Path) -> None:
    from support.factory import build_clean_repo

    assert license.scan(Snapshot(build_clean_repo(tmp_path / "clean"))).candidates == []
