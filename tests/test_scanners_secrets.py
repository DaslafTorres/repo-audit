from __future__ import annotations

from pathlib import Path

from repo_audit.scanners import secrets
from repo_audit.snapshot import Snapshot
from support.factory import build_minimal


def scan(root: Path):
    return secrets.scan(Snapshot(root))


def test_detects_aws_access_key(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    (root / "config.py").write_text('AWS_ACCESS_KEY = "AKIAQWERTYUIOPASDFGH"\n', encoding="utf-8")

    report = scan(root)
    assert [candidate.rule for candidate in report.candidates] == ["secrets.aws_access_key"]


def test_ignores_documented_example_key(tmp_path: Path) -> None:
    # build_minimal already contains AKIAIOSFODNN7EXAMPLE, the canonical example key.
    assert scan(build_minimal(tmp_path / "repo")).candidates == []


def test_ignores_env_example_files(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    (root / ".env.example").write_text(
        "OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz123456\n", encoding="utf-8"
    )
    assert scan(root).candidates == []


def test_ignores_lockfiles(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    (root / "package-lock.json").write_text(
        '"token": "ghp_abcdefghijklmnopqrstuvwxyz0123456789"\n', encoding="utf-8"
    )
    assert scan(root).candidates == []


def test_detects_high_entropy_assignment(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    (root / "settings.py").write_text('API_KEY = "Zx9Qw3Lm7Np2Rt5Vb8Yc1"\n', encoding="utf-8")

    report = scan(root)
    assert [candidate.rule for candidate in report.candidates] == ["secrets.quoted_assignment"]
    assert report.candidates[0].confidence < 1.0


def test_low_entropy_values_are_not_flagged(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    (root / "settings.py").write_text('SECRET = "aaaaaaaaaaaaaaaaaaaaaaaa"\n', encoding="utf-8")
    assert scan(root).candidates == []


def test_check_reports_failure_when_found(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    (root / "config.py").write_text('AWS_ACCESS_KEY = "AKIAQWERTYUIOPASDFGH"\n', encoding="utf-8")

    report = scan(root)
    check = next(check for check in report.checks if check.rule == "secrets.none_committed")
    assert check.passed is False
