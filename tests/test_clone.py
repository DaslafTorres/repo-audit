from __future__ import annotations

from pathlib import Path

import pytest

from repo_audit.clone import parse_repo_url, temporary_clone
from repo_audit.errors import CloneRejectedError
from support.factory import build_minimal, init_git_repo


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/DaslafTorres/repo-audit", ("DaslafTorres", "repo-audit")),
        ("https://github.com/DaslafTorres/repo-audit.git", ("DaslafTorres", "repo-audit")),
        ("https://github.com/DaslafTorres/repo-audit/", ("DaslafTorres", "repo-audit")),
        ("  https://github.com/a/b  ", ("a", "b")),
    ],
)
def test_parse_valid_urls(url: str, expected: tuple[str, str]) -> None:
    assert parse_repo_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://github.com/a/b",
        "git@github.com:a/b.git",
        "ssh://git@github.com/a/b",
        "https://gitlab.com/a/b",
        "https://github.com.evil.com/a/b",
        "https://user:pw@github.com/a/b",
        "https://github.com/a/b?ref=main",
        "https://github.com/a/b#readme",
        "https://github.com/a",
        "https://github.com/a/b/tree/main",
        "https://github.com/a/.git",
        "C:\\tmp\\repo",
    ],
)
def test_reject_invalid_urls(url: str) -> None:
    with pytest.raises(CloneRejectedError):
        parse_repo_url(url)


def test_local_clone_is_bounded_and_cleaned_up(tmp_path: Path) -> None:
    source = build_minimal(tmp_path / "source")
    init_git_repo(source)

    workdir = tmp_path / "work"
    with temporary_clone(str(source), workdir=workdir, allow_local=True) as result:
        assert "README.md" in result.snapshot
        assert result.owner is None
        assert result.directory.exists()
        hooks = result.directory / ".git" / "hooks"
        assert not any(path.is_file() for path in hooks.iterdir())

    assert not result.directory.exists()


def test_local_clone_tracks_git_metadata(tmp_path: Path) -> None:
    source = build_minimal(tmp_path / "source")
    init_git_repo(source)

    with temporary_clone(str(source), workdir=tmp_path, allow_local=True) as result:
        head = result.snapshot.root / ".git" / "HEAD"
        assert head.is_file()
