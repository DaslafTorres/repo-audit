from __future__ import annotations

from pathlib import Path

from repo_audit.scanners import dependencies
from repo_audit.snapshot import Snapshot
from support.factory import build_dirty_repo, build_minimal, write_file


def rules(root: Path) -> list[str]:
    return [candidate.rule for candidate in dependencies.scan(Snapshot(root)).candidates]


def test_flags_unbounded_pyproject_range_without_lock(tmp_path: Path) -> None:
    assert "dependencies.unbounded_range" in rules(build_dirty_repo(tmp_path / "dirty"))


def test_lockfile_makes_ranges_reproducible(tmp_path: Path) -> None:
    root = build_dirty_repo(tmp_path / "dirty")
    write_file(root, "uv.lock", "version = 1\n")
    assert "dependencies.unbounded_range" not in rules(root)


def test_flags_unpinned_requirement(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    write_file(root, "requirements.txt", "requests\npydantic==2.0\n")
    report = dependencies.scan(Snapshot(root))
    assert [candidate.line_start for candidate in report.candidates] == [1]


def test_flags_npm_range_without_lock(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    write_file(
        root,
        "package.json",
        '{\n  "dependencies": {\n    "react": "^18.2.0"\n  }\n}\n',
    )
    assert "dependencies.npm_range_without_lock" in rules(root)


def test_flags_git_dependency(tmp_path: Path) -> None:
    root = build_minimal(tmp_path / "repo")
    write_file(
        root,
        "requirements.txt",
        "demo @ git+https://github.com/example/demo.git\n",
    )
    assert "dependencies.unversioned_source" in rules(root)
