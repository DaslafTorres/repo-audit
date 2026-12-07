from __future__ import annotations

from pathlib import Path

from repo_audit.scanners import docker
from repo_audit.snapshot import Snapshot
from support.factory import build_clean_repo, build_dirty_repo


def rules(root: Path) -> set[str]:
    return {candidate.rule for candidate in docker.scan(Snapshot(root)).candidates}


def test_flags_unpinned_base_image(tmp_path: Path) -> None:
    assert "docker.base_not_pinned" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_flags_missing_user(tmp_path: Path) -> None:
    assert "docker.no_user" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_flags_missing_dockerignore(tmp_path: Path) -> None:
    assert "docker.no_dockerignore" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_flags_copy_all(tmp_path: Path) -> None:
    assert "docker.copy_all" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_pinned_image_with_no_dockerfile_is_not_reported(tmp_path: Path) -> None:
    root = build_clean_repo(tmp_path / "clean")
    (root / "Dockerfile").unlink()
    report = docker.scan(Snapshot(root))
    assert report.candidates == []
    assert report.checks[0].rule == "docker.dockerfile_present"
    assert report.checks[0].passed is False


def test_clean_repository_has_no_docker_candidates(tmp_path: Path) -> None:
    assert docker.scan(Snapshot(build_clean_repo(tmp_path / "clean"))).candidates == []


def test_latest_tag_is_high_severity(tmp_path: Path) -> None:
    root = build_clean_repo(tmp_path / "clean")
    (root / "Dockerfile").write_text("FROM python:latest\nUSER app\n", encoding="utf-8")

    candidates = docker.scan(Snapshot(root)).candidates
    base = next(candidate for candidate in candidates if candidate.rule == "docker.base_not_pinned")
    assert base.severity_hint.value == "high"
