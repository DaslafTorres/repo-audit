from __future__ import annotations

from pathlib import Path

from repo_audit.scanners import run_all
from repo_audit.snapshot import Snapshot
from support.factory import build_clean_repo


def test_clean_repository_has_no_candidates(tmp_path: Path) -> None:
    report = run_all(Snapshot(build_clean_repo(tmp_path / "clean")))
    assert report.candidates == [
        f"{candidate.rule} @ {candidate.path}:{candidate.line_start}"
        for candidate in report.candidates
    ]


def test_clean_repository_passes_every_check(tmp_path: Path) -> None:
    report = run_all(Snapshot(build_clean_repo(tmp_path / "clean")))
    failed = [check.rule for check in report.checks if not check.passed]
    assert failed == []
