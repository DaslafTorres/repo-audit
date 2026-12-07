from __future__ import annotations

from pathlib import Path

from repo_audit.scanners import ci
from repo_audit.snapshot import Snapshot
from support.factory import build_clean_repo, build_dirty_repo, build_minimal, write_file


def rules(root: Path) -> set[str]:
    return {candidate.rule for candidate in ci.scan(Snapshot(root)).candidates}


def test_flags_outdated_action_major(tmp_path: Path) -> None:
    assert "ci.outdated_action" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_flags_unpinned_action(tmp_path: Path) -> None:
    assert "ci.action_not_pinned" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_flags_missing_pull_request_trigger(tmp_path: Path) -> None:
    assert "ci.no_pull_request_trigger" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_flags_missing_test_step(tmp_path: Path) -> None:
    assert "ci.no_test_step" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_flags_missing_workflow(tmp_path: Path) -> None:
    assert "ci.no_workflow" in rules(build_minimal(tmp_path / "minimal"))


def test_pull_request_target_is_high(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    write_file(
        root,
        ".github/workflows/ci.yml",
        "name: ci\non:\n  pull_request_target:\njobs:\n  test:\n    steps:\n      - run: pytest\n",
    )

    candidates = ci.scan(Snapshot(root)).candidates
    target = next(
        candidate for candidate in candidates if candidate.rule == "ci.pull_request_target"
    )
    assert target.severity_hint.value == "high"


def test_clean_repository_has_no_ci_candidates(tmp_path: Path) -> None:
    assert ci.scan(Snapshot(build_clean_repo(tmp_path / "clean"))).candidates == []
